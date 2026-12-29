//! Temporary test module used only by compare.py, excluded from bootstrap.patch.
use super::*;

fn sample(generation: u64) -> [u64; 2] {
    let url = Url::parse("https://example.org/article?item=8").unwrap();
    let state = State::new(Dom::new(url.clone(), 200, "<body>", generation).unwrap());
    let (_, receive) = mpsc::channel(2);
    let page = PageLoop {
        state,
        network: Arc::new(Network::new(crate::security::NetworkPolicy::new(false))),
        stores: Default::default(),
        javascript: true,
        receive,
        token: CancellationToken::new(),
    };

    // The network, DOM and page worker are already constructed. The VM,
    // Context, globals, module graph and host bindings are new on every row.
    let start = Instant::now();
    let vm = Runtime::new().unwrap();
    vm.set_memory_limit(HEAP_BYTES);
    vm.set_max_stack_size(512 * 1024);
    let deadline = Rc::new(Cell::new(Instant::now() + TURN_BUDGET));
    let clock = deadline.clone();
    let stop = page.token.clone();
    vm.set_interrupt_handler(Some(Box::new(move || {
        stop.is_cancelled() || Instant::now() >= clock.get()
    })));
    let context = Context::full(&vm).unwrap();
    let modules = modules::Modules::install(
        &vm,
        url.clone(),
        url.clone(),
        page.network.clone(),
        page.token.clone(),
        deadline.clone(),
        &[],
    )
    .unwrap();
    context.with(|ctx| {
        let _imports = dynamic::Imports::install(&ctx, modules);
        let binding = Instant::now();
        let _dispatch =
            with_binding_budget(&deadline, &page.token, || page.bind(&ctx, &url)).unwrap();
        let end = Instant::now();
        assert!(deadline.get() <= end + Duration::from_millis(300));
        // Outside the measured region, check a live DOM binding in each VM.
        let valid: bool = ctx
            .eval(
                r#"document.nodeType === Node.DOCUMENT_NODE
            && new Event("probe").eventPhase === Event.NONE && XMLHttpRequest.DONE === 4
            && DOMException.ABORT_ERR === 20 && !("oldRealm" in Node.prototype)
            && (Node.prototype.oldRealm = true)"#,
            )
            .unwrap();
        assert!(valid);
        [
            end.duration_since(binding).as_nanos() as u64,
            end.duration_since(start).as_nanos() as u64,
        ]
    })
}

#[tokio::test]
#[ignore = "offline bootstrap timing only"]
async fn measure() {
    let n: u64 = std::env::var("QUICK150_SAMPLES").unwrap().parse().unwrap();
    assert!((10..=1000).contains(&n));
    let cold = sample(1);
    let warm: Vec<_> = (2..=n + 1).map(sample).collect();
    let sha = ring::digest::digest(&ring::digest::SHA256, include_bytes!("../web.js"));
    println!(
        "QUICK150={}",
        json!({"web_sha": sha.as_ref(), "cold": cold, "warm": warm})
    );
}
