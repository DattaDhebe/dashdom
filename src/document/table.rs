//! Read one native table, retaining only the requested rows and active spans.

use super::{redact_url, semantics::hidden_by_markup, Dom, ElementRef, Node, Serialize};
use ego_tree::iter::Edge;

const MAX_COLUMNS: usize = 32;
const MAX_CHARS: usize = 256;

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct TablePage {
    pub url: String,
    pub revision: u64,
    pub index: usize,
    pub table_count: usize,
    pub caption: String,
    pub columns: Vec<String>,
    pub rows: Vec<Vec<String>>,
    pub offset: usize,
    pub total: usize,
    pub next_offset: Option<usize>,
    /// A caption, column label or returned cell exceeded the character limit.
    pub truncated: bool,
}

// Traverse connected nodes without repeatedly walking their ancestor chains.
// Nested tables have their own index but contribute no text to a parent cell.
fn visible(root: ElementRef<'_>, skip_tables: bool) -> impl Iterator<Item = Edge<'_, Node>> {
    let mut skip = None;
    root.traverse().filter(move |edge| {
        let node = match *edge {
            Edge::Close(node) => {
                if skip == Some(node.id()) {
                    skip = None;
                    return false;
                }
                return skip.is_none();
            }
            Edge::Open(_) if skip.is_some() => return false,
            Edge::Open(node) => node,
        };
        if let Some(el) = ElementRef::wrap(node) {
            let name = el.value().name();
            if matches!(
                name,
                "input" | "textarea" | "select" | "option" | "datalist"
            ) || hidden_by_markup(el)
            {
                skip = Some(node.id());
                return false;
            }
            if skip_tables && name == "table" {
                // The opening edge still separates text on either side.
                skip = Some(node.id());
            }
        }
        true
    })
}

fn text(el: ElementRef<'_>, truncated: &mut bool) -> String {
    // Keep inline fragments adjacent, including punctuation and digits.
    // A block separates its content from both the preceding and following text.
    let parts = visible(el, true).filter_map(|edge| {
        let node = match edge {
            Edge::Open(node) => {
                if let Some(t) = node.value().as_text() {
                    return Some(&**t);
                }
                node
            }
            Edge::Close(node) => node,
        };
        matches!(
            node.value().as_element()?.name(),
            "br" | "hr"
                | "div"
                | "p"
                | "li"
                | "ul"
                | "ol"
                | "dl"
                | "dt"
                | "dd"
                | "h1"
                | "h2"
                | "h3"
                | "h4"
                | "h5"
                | "h6"
                | "pre"
                | "blockquote"
                | "table"
                | "article"
                | "section"
                | "main"
                | "aside"
                | "header"
                | "footer"
                | "address"
                | "nav"
                | "figure"
                | "figcaption"
                | "form"
                | "fieldset"
                | "details"
                | "summary"
        )
        .then_some(" ")
    });
    let mut value = String::new();
    let mut length = 0;
    let mut space = false;
    for ch in parts.flat_map(str::chars) {
        if ch.is_whitespace() {
            space = length > 0;
            continue;
        }
        if length + usize::from(space) >= MAX_CHARS {
            *truncated = true;
            break;
        }
        if space {
            value.push(' ');
            length += 1;
            space = false;
        }
        value.push(ch);
        length += 1;
    }
    value
}

fn cells(row: ElementRef<'_>) -> impl Iterator<Item = ElementRef<'_>> {
    row.child_elements()
        .filter(|el| matches!(el.value().name(), "th" | "td"))
}

fn span(cell: ElementRef<'_>, name: &str) -> Result<usize, String> {
    let value = cell.attr(name).unwrap_or("1").trim();
    value
        .parse::<usize>()
        .ok()
        .filter(|&n| match name {
            "colspan" => n > 0,
            _ => n <= 65534,
        })
        .ok_or_else(|| format!("invalid table {name}"))
}

#[derive(Clone, Default)]
struct Slot {
    remaining: usize,
    text: String,
    clipped: bool,
}

type Grid = [Slot; MAX_COLUMNS];

impl TablePage {
    fn row(
        &mut self,
        row: ElementRef<'_>,
        section: &str,
        grid: &mut Grid,
        limit: usize,
    ) -> Result<(), String> {
        // Span lengths count physical rows, including those hidden from output.
        for slot in grid.iter_mut() {
            if slot.remaining > 0 {
                slot.remaining -= 1;
                if slot.remaining == 0 {
                    *slot = Slot::default();
                }
            }
        }
        // Only a new rowspan can carry geometry from a hidden row into the
        // following visible rows. Carry those positions with blank values.
        let hidden = hidden_by_markup(row);
        if hidden && !cells(row).any(|cell| cell.attr("rowspan").is_some()) {
            return Ok(());
        }
        let header = section == "thead"
            || (section != "tfoot"
                && self.total == 0
                && cells(row).filter(|el| !hidden_by_markup(*el)).all(|el| {
                    el.value().name() == "th"
                        && !el.attr("scope").is_some_and(|s| {
                            s.eq_ignore_ascii_case("row") || s.eq_ignore_ascii_case("rowgroup")
                        })
                }));
        let mut column = 0;
        for cell in cells(row) {
            while column < MAX_COLUMNS && grid[column].remaining != 0 {
                column += 1;
            }
            let width = span(cell, "colspan")?;
            let height = span(cell, "rowspan")?;
            if width > MAX_COLUMNS - column {
                return Err("table exceeds 32 columns".into());
            }
            let end = column + width;
            if grid[column..end].iter().any(|slot| slot.remaining != 0) {
                return Err("overlapping table spans".into());
            }
            if end > self.columns.len() && (!hidden || height != 1) {
                self.columns.resize(end, String::new());
            }
            // rowspan=0 extends to the end of this row group. No span
            // allocates extra rows or generates rows absent from the DOM.
            let remaining = if height == 0 { usize::MAX } else { height };
            let mut clipped = false;
            // Hidden cells occupy their slots, preserving the labels of later values.
            let needed = header
                || (self.rows.len() < limit && remaining > self.offset.saturating_sub(self.total));
            let value = if !hidden && needed && !hidden_by_markup(cell) {
                text(cell, &mut clipped)
            } else {
                String::new()
            };
            if header && !value.is_empty() {
                self.truncated |= clipped;
                // Append only when the cell starts, so rowspan labels appear once.
                for label in &mut self.columns[column..end] {
                    if !label.is_empty() {
                        label.push_str(" / ");
                    }
                    label.push_str(&value);
                    if let Some((cut, _)) = label.char_indices().nth(MAX_CHARS) {
                        label.truncate(cut);
                        self.truncated = true;
                    }
                }
            }
            grid[column..end].fill(Slot {
                remaining,
                text: value,
                clipped,
            });
            column = end;
        }
        if !hidden && !header && grid.iter().any(|slot| slot.remaining > 0) {
            if self.total >= self.offset && self.rows.len() < limit {
                let mut values = Vec::with_capacity(self.columns.len());
                for slot in &grid[..self.columns.len()] {
                    self.truncated |= slot.clipped;
                    values.push(slot.text.clone());
                }
                self.rows.push(values);
            }
            self.total += 1;
        }
        Ok(())
    }
}

impl Dom {
    pub(crate) fn table(
        &self,
        index: usize,
        offset: usize,
        limit: usize,
    ) -> Result<TablePage, String> {
        if !(1..=20).contains(&limit) {
            return Err("table limit must be between 1 and 20".into());
        }
        let mut tables = visible(self.html.root_element(), false)
            .filter_map(|edge| match edge {
                Edge::Open(node) => ElementRef::wrap(node),
                Edge::Close(_) => None,
            })
            .filter(|el| {
                el.value().name.ns == html5ever::ns!(html) && el.value().name() == "table"
            });
        let table = tables.nth(index).ok_or("no matching table")?;
        let mut page = TablePage {
            url: redact_url(&self.url),
            revision: self.revision,
            index,
            table_count: index + 1 + tables.count(),
            caption: String::new(),
            columns: Vec::new(),
            rows: Vec::new(),
            offset,
            total: 0,
            next_offset: None,
            truncated: false,
        };
        let mut grid = Grid::default();
        for child in table.child_elements() {
            let section = child.value().name();
            match section {
                // Script-created rows may have no row-group element.
                "tr" => page.row(child, section, &mut grid, limit)?,
                _ if hidden_by_markup(child) => continue,
                "caption" if page.caption.is_empty() => {
                    page.caption = text(child, &mut page.truncated);
                }
                "thead" | "tbody" | "tfoot" => {
                    let mut group = Grid::default();
                    for row in child.child_elements() {
                        if row.value().name() == "tr" {
                            page.row(row, section, &mut group, limit)?;
                        }
                    }
                    grid = Grid::default();
                }
                _ => {}
            }
        }
        if offset > page.total {
            return Err("table offset exceeds total".into());
        }
        // A later row can establish a wider table, even on another page.
        for row in &mut page.rows {
            row.resize(page.columns.len(), String::new());
        }
        let end = offset + page.rows.len();
        page.next_offset = (end < page.total).then_some(end);
        Ok(page)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use url::Url;

    fn document(html: &str) -> Dom {
        Dom::new(
            Url::parse("https://example.org/?token=private").unwrap(),
            200,
            html,
            7,
        )
        .unwrap()
    }

    #[test]
    fn page_boundaries_preserve_spans_and_multilevel_headers() {
        let dom = document(
            "<table><caption>鉄道 &nbsp; 時刻表</caption>
             <thead><tr><th rowspan=2>駅<th colspan=2>時刻<tr><td>着<td>発</thead>
             <tbody><tr><th scope=rowgroup rowspan=0>東京<td>08:20<td>08:22
                    <tr><td colspan=2>運休</tbody>
             <tbody><tr><th scope=row>دبي<td><td>10:05</tbody></table>",
        );
        let first = dom.table(0, 0, 1).unwrap();
        assert_eq!(first.caption, "鉄道 時刻表");
        assert_eq!(first.columns, ["駅", "時刻 / 着", "時刻 / 発"]);
        assert_eq!(first.rows, [["東京", "08:20", "08:22"]]);
        assert_eq!((first.total, first.next_offset), (3, Some(1)));
        assert_eq!(first.revision, dom.revision);
        assert!(!first.url.contains("private"));
        assert!(!first.truncated);
        let rest = dom.table(0, 1, 20).unwrap();
        assert_eq!(rest.columns, first.columns);
        assert_eq!(rest.rows, [["東京", "運休", "運休"], ["دبي", "", "10:05"]]);
        assert_eq!((rest.offset, rest.total, rest.next_offset), (1, 3, None));
    }

    #[test]
    fn hidden_subtrees_form_values_and_nested_tables_stay_out_of_parent_text() {
        let dom = document(
            "<div hidden><table></table></div><table style='display: none'></table>
             <table><caption>A <b aria-hidden=true>secret</b> B</caption>
             <tr><th>Place<th>Notes
             <tr hidden><td>secret</td></tr>
             <tr><th scope=row>Pune<td>one <input value=secret><textarea>secret</textarea>
                 <select><option>secret</option></select><script>secret</script>
                 <span inert>secret</span><span style='visibility:hidden'>secret</span>
                 <table><tr><td>nested</table> two</td></tr>
             <tbody hidden><tr><td>secret</tbody></table>
             <table><tr><td>last</table>",
        );
        let parent = dom.table(0, 0, 20).unwrap();
        assert_eq!(parent.table_count, 3);
        assert_eq!(parent.caption, "A B");
        assert_eq!(parent.columns, ["Place", "Notes"]);
        assert_eq!(parent.rows, [["Pune", "one two"]]);
        let nested = dom.table(1, 0, 20).unwrap();
        assert_eq!((nested.index, nested.table_count), (1, 3));
        assert_eq!(nested.rows, [["nested"]]);
        assert_eq!(dom.table(2, 0, 1).unwrap().rows, [["last"]]);
        assert!(dom.table(3, 0, 1).is_err());
    }

    #[test]
    fn later_rows_determine_width_even_when_not_returned() {
        let dom = document(
            "<table><tr><th scope=row>first<tr><td rowspan=2>X<td>Y
             <tr><td></td><td>Z</table>",
        );
        let first = dom.table(0, 0, 1).unwrap();
        assert_eq!(first.columns, ["", "", ""]);
        assert_eq!(first.rows, [["first", "", ""]]);
        assert_eq!(dom.table(0, 2, 1).unwrap().rows, [["X", "", "Z"]]);
        let end = dom.table(0, 3, 1).unwrap();
        assert!(end.rows.is_empty());
        assert_eq!(end.next_offset, None);
        assert!(dom.table(0, 4, 1).is_err());
        assert!(dom.table(0, 0, 0).is_err());
        assert!(dom.table(0, 0, 21).is_err());
    }

    #[test]
    fn inline_markup_preserves_digits_and_words_while_blocks_separate_text() {
        let page = document(
            "<table><caption>東<span>京</span></caption>
             <tr><th>Co<b>st</b><th>Details
             <tr><td>$1,<b>234</b>.50<td>A<br>B<div>C</div>D &nbsp; E
             <tr><td>5<span hidden>secret</span>%<td>Before<table></table>After</table>",
        )
        .table(0, 0, 20)
        .unwrap();
        assert_eq!(page.caption, "東京");
        assert_eq!(page.columns, ["Cost", "Details"]);
        assert_eq!(
            page.rows,
            [["$1,234.50", "A B C D E"], ["5%", "Before After"]]
        );
    }

    #[test]
    fn hidden_cells_leave_blanks_and_hidden_rows_consume_rowspans() {
        let dom = document(
            "<table><tr><th>City<th hidden>secret<th>Count
             <tr><td rowspan=2>A<td hidden>secret<td>1
             <tr hidden><td>secret<td>secret
             <tr><td>B<td aria-hidden=true rowspan=2>secret<td>2
             <tr><td>C<td>3
             <tr><td style='display:none' colspan=2>secret<td>4</table>",
        );
        let page = dom.table(0, 0, 20).unwrap();
        assert_eq!(page.columns, ["City", "", "Count"]);
        assert_eq!(page.total, 4);
        assert_eq!(
            page.rows,
            [
                ["A", "", "1"],
                ["B", "", "2"],
                ["C", "", "3"],
                ["", "", "4"]
            ]
        );
        assert_eq!(dom.table(0, 1, 1).unwrap().rows, [["B", "", "2"]]);
        assert_eq!(dom.table(0, 2, 1).unwrap().rows, [["C", "", "3"]]);
    }

    #[test]
    fn a_span_started_in_a_hidden_row_reserves_only_its_position() {
        let dom = document(
            "<table><tr><th>City<th>Day<th>Count
             <tr aria-hidden=true><td>secret<td rowspan=2>secret<td>secret
             <tr><td>A<td>1<tr><td>B<td>Tue<td>2</table>",
        );
        let page = dom.table(0, 0, 20).unwrap();
        assert_eq!(page.columns, ["City", "Day", "Count"]);
        assert_eq!(page.rows, [["A", "", "1"], ["B", "Tue", "2"]]);
        assert_eq!(page.total, 2);
    }

    #[test]
    fn clip_on_scalar_boundaries_and_report_only_returned_content() {
        let line = "🚆".repeat(256);
        let dom = document(&format!(
            "<table><tr><td>{line}<tr><td rowspan=2>{line}X<tr><td>last</table>
             <table><caption>{line}X</caption></table>
             <table><tr><th>{line}<tr><th>sub</table>"
        ));
        assert!(!dom.table(0, 0, 1).unwrap().truncated);
        let last = dom.table(0, 2, 1).unwrap();
        assert!(last.truncated);
        assert_eq!(last.rows[0][0], line);
        let caption = dom.table(1, 0, 1).unwrap();
        assert!(caption.truncated);
        assert_eq!(caption.caption, line);
        let label = dom.table(2, 0, 1).unwrap();
        assert!(label.truncated);
        assert_eq!(label.columns[0], line);
    }

    #[test]
    fn invalid_geometry_is_never_silently_shifted_or_partially_returned() {
        for row in [
            "<td colspan=0>",
            "<td rowspan=-1>",
            "<td rowspan=65535>",
            "<td colspan=18446744073709551615>",
            "<td colspan=32><td>",
            "<td>X<td rowspan=2>Y<tr><td colspan=2>Z",
        ] {
            let dom = document(&format!("<table><tr><td>ok<tr>{row}</table>"));
            assert!(dom.table(0, 0, 1).is_err(), "{row}");
        }
        let dom = document("<table><tr><td colspan=32>valid</table>");
        assert_eq!(dom.table(0, 0, 1).unwrap().rows[0].len(), 32);
    }
}
