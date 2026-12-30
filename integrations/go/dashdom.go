// Package dashdom reads a bounded prefix of static page text with a local
// DashDOM executable. Each Read starts a fresh process.
package dashdom

import (
	"context"
	"encoding/json"
	"errors"
	"net/netip"
	"net/url"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

var (
	ErrInput    = errors.New("dashdom: invalid executable, address, origin or limits")
	ErrPolicy   = errors.New("dashdom: browser policy denied the read")
	ErrBrowser  = errors.New("dashdom: executable or read failed")
	ErrOutput   = errors.New("dashdom: process output exceeded a byte limit")
	ErrResponse = errors.New("dashdom: invalid text response")
)

// Client needs an absolute path to a trusted executable and one exact HTTPS
// origin. The zero timeout selects 30 seconds. The maximum is 70 seconds.
type Client struct {
	Binary  string
	Origin  string
	Timeout time.Duration
}

// Page contains untrusted page data. Total counts Unicode code points
// in the full normalized text, including the part beyond this prefix.
type Page struct {
	URL   string `json:"url"`
	Text  string `json:"text"`
	Total int    `json:"total"`
}

// Read navigates once without JavaScript. Limit is 1 to 4000 Unicode
// code points. Only the caller configures the executable and allowed origin.
func (c Client) Read(ctx context.Context, address string, limit int) (Page, error) {
	if ctx == nil || !filepath.IsAbs(c.Binary) || strings.ContainsRune(c.Binary, 0) ||
		(runtime.GOOS == "windows" && !strings.EqualFold(filepath.Ext(c.Binary), ".exe")) ||
		c.Timeout < 0 || c.Timeout > 70*time.Second || limit < 1 || limit > 4000 {
		return Page{}, ErrInput
	}
	origin := exactOrigin(c.Origin, true)
	if origin == "" || origin != exactOrigin(address, false) {
		return Page{}, ErrInput
	}
	if c.Timeout == 0 {
		c.Timeout = 30 * time.Second
	}
	ctx, cancel := context.WithTimeout(ctx, c.Timeout)
	defer cancel()
	if err := ctx.Err(); err != nil {
		return Page{}, err
	}

	cmd := exec.CommandContext(ctx, c.Binary, "--https-only", "--allow-origin="+origin,
		"--json-errors", "navigate", "--no-js", "--text", "--limit", strconv.Itoa(limit), "--", address)
	cmd.WaitDelay = time.Second
	out := &boundedOutput{limit: 64 * 1024, cancel: cancel}
	diag := &boundedOutput{limit: 4096, cancel: cancel}
	cmd.Stdout, cmd.Stderr = out, diag
	err := cmd.Run()
	if out.overflow || diag.overflow {
		return Page{}, ErrOutput
	}
	if ctx.Err() != nil {
		return Page{}, ctx.Err()
	}
	if err != nil {
		var failure struct {
			Diagnostic struct{ Code string }
		}
		if json.Unmarshal(diag.data, &failure) == nil && failure.Diagnostic.Code == "policy" {
			return Page{}, ErrPolicy
		}
		return Page{}, ErrBrowser
	}

	// Pointers distinguish omitted fields from legitimate empty text or zeros.
	var doc struct {
		URL    string
		Text   *string
		Offset *int
		Total  *int
	}
	if !utf8.Valid(out.data) || json.Unmarshal(out.data, &doc) != nil ||
		doc.Text == nil || doc.Offset == nil || *doc.Offset != 0 || doc.Total == nil ||
		utf8.RuneCountInString(*doc.Text) != min(limit, *doc.Total) ||
		exactOrigin(doc.URL, false) != origin {
		return Page{}, ErrResponse
	}
	return Page{URL: doc.URL, Text: *doc.Text, Total: *doc.Total}, nil
}

type boundedOutput struct {
	data     []byte
	limit    int
	cancel   context.CancelFunc
	overflow bool
}

func (w *boundedOutput) Write(p []byte) (int, error) {
	if len(p) > w.limit-len(w.data) {
		w.overflow = true
		w.cancel()
		return 0, ErrOutput
	}
	w.data = append(w.data, p...)
	return len(p), nil
}

var (
	dnsLabel = regexp.MustCompile(`^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$`)
	numeric  = regexp.MustCompile(`^([0-9]+|0[xX][0-9a-fA-F]*)$`)
)

// A conservative common subset of net/url and DashDOM's native URL parser.
// Forward the configured origin separately so the engine checks redirects.
func exactOrigin(raw string, originOnly bool) string {
	if len(raw) > 8192 || !utf8.ValidString(raw) || strings.ContainsAny(raw, "\\?#") ||
		strings.IndexFunc(raw, unicode.IsControl) >= 0 || strings.IndexFunc(raw, unicode.IsSpace) >= 0 {
		return ""
	}
	u, err := url.Parse(raw)
	if err != nil || u.Scheme != "https" || u.User != nil || u.Hostname() == "" ||
		strings.HasSuffix(u.Host, ":") || strings.Contains(u.Host, "%") ||
		(originOnly && u.EscapedPath() != "" && u.EscapedPath() != "/") {
		return ""
	}
	host := u.Hostname()
	if ip, err := netip.ParseAddr(host); err == nil {
		if ip.Is6() {
			host = "[" + ip.String() + "]"
		} else if strings.HasPrefix(u.Host, "[") {
			return ""
		}
	} else {
		if len(host) > 253 || strings.HasPrefix(u.Host, "[") {
			return ""
		}
		labels := strings.Split(host, ".")
		for _, label := range labels {
			if !dnsLabel.MatchString(label) {
				return ""
			}
		}
		// Reject alternative numeric forms of IPv4.
		if numeric.MatchString(labels[len(labels)-1]) {
			return ""
		}
		host = strings.ToLower(host)
	}
	if port := u.Port(); port != "" {
		n, err := strconv.ParseUint(port, 10, 16)
		if err != nil || n == 0 {
			return ""
		}
		if n != 443 {
			host += ":" + strconv.Itoa(int(n))
		}
	}
	return "https://" + host
}
