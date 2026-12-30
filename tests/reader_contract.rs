//! A downstream consumer of the small v2 interface. No private modules or network.
use dashdom::reader::{ReadError, StaticReader, TextWindow};

fn consume(window: TextWindow) -> Option<usize> {
    // Fail at compile time if any documented field becomes private or changes type.
    let _: serde_json::Value = serde_json::to_value(&window).unwrap();
    let _: u16 = window.status;
    let _: String = window.title;
    let _: String = window.text;
    let _: usize = window.offset;
    let _: usize = window.total;
    window.next_offset
}

#[tokio::test]
async fn cloned_reader_can_run_in_an_application_task() {
    let original = StaticReader::new("https://example.org").unwrap();
    let reader = original.clone();
    let task = tokio::spawn(async move {
        reader
            .read_window("https://example.org/", 0, 0)
            .await
            .map(consume)
    });
    assert_eq!(task.await.unwrap(), Err(ReadError::InvalidWindow));
    assert_eq!(
        original.read("relative").await.map(consume),
        Err(ReadError::Destination)
    );
}

#[test]
fn stable_codes_are_available_through_the_public_crate() {
    use ReadError::*;
    for (error, code) in [
        (InvalidOrigin, "invalid_origin"),
        (Destination, "destination"),
        (InvalidWindow, "invalid_window"),
        (Timeout, "timeout"),
        (Request, "request"),
        (Limit, "limit"),
        (Document, "document"),
    ] {
        let _: &dyn std::error::Error = &error;
        assert_eq!(error.code(), code);
    }
}
