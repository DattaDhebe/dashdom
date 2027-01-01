//! Private body helpers. JS owns all buffers and the per-page blob registry.
use crate::network::MAX_RESPONSE_BYTES;
use ring::rand::{SecureRandom, SystemRandom};
use rquickjs::{ArrayBuffer, Ctx, Exception, Function, Result, TypedArray};

fn encode<'js>(ctx: Ctx<'js>, text: rquickjs::String<'js>) -> Result<ArrayBuffer<'js>> {
    let text = text.to_cstring()?.validate()?;
    if text.as_bytes().len() > MAX_RESPONSE_BYTES {
        return Err(Exception::throw_range(&ctx, "body size limit exceeded"));
    }
    ArrayBuffer::new_copy(ctx, text.as_bytes())
}

fn decode(ctx: Ctx<'_>, input: TypedArray<'_, u8>) -> Result<String> {
    // SAFETY: these private byte views belong to the current QuickJS runtime.
    // The synchronous decoder only borrows the view until it has produced
    // owned Rust data. It cannot call JS, detach or resize the backing store.
    // Construct JS exceptions only after the borrow ends.
    let result = unsafe { input.as_bytes() }.map(crate::network::decode_body_view);
    match result {
        Some(Ok(text)) => Ok(text),
        Some(Err(_)) => Err(Exception::throw_range(&ctx, "decoded body too large")),
        None => Err(Exception::throw_type(&ctx, "detached body")),
    }
}

fn blob_id(ctx: Ctx<'_>) -> Result<String> {
    let mut bytes = [0_u8; 16];
    SystemRandom::new()
        .fill(&mut bytes)
        .map_err(|_| Exception::throw_internal(&ctx, "blob identifier unavailable"))?;
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    let hex = format!("{:032x}", u128::from_be_bytes(bytes));
    Ok(format!(
        "{}-{}-{}-{}-{}",
        &hex[..8],
        &hex[8..12],
        &hex[12..16],
        &hex[16..20],
        &hex[20..]
    ))
}

pub(super) fn install<'js>(ctx: &Ctx<'js>, host: &Function<'js>, allowed: bool) -> Result<()> {
    host.prop("blobAllowed", allowed)?;
    host.prop(
        "nativeLineEnding",
        if cfg!(windows) { "\r\n" } else { "\n" },
    )?;
    host.set("blobId", Function::new(ctx.clone(), blob_id)?)?;
    host.set("decodeBody", Function::new(ctx.clone(), decode)?)?;
    host.set("encodeBody", Function::new(ctx.clone(), encode)?)
}

#[cfg(test)]
mod tests {
    use super::*;
    use rquickjs::{Context, Runtime};

    #[test]
    fn private_helpers_preserve_nuls_and_use_random_v4_identifiers() {
        let runtime = Runtime::new().unwrap();
        let context = Context::full(&runtime).unwrap();
        context.with(|ctx| {
            let host = Function::new(ctx.clone(), || ()).unwrap();
            install(&ctx, &host, false).unwrap();
            let ending: String = host.get("nativeLineEnding").unwrap();
            assert_eq!(ending, if cfg!(windows) { "\r\n" } else { "\n" });
            ctx.globals().set("host", host).unwrap();
            assert!(ctx
                .eval::<bool, _>(
                    r#"
                    const a = host.blobId(), b = host.blobId();
                    const valid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
                    const bytes = host.encodeBody("a\x00\n\r\né");
                    a !== b && valid.test(a) && valid.test(b) &&
                        !Reflect.set(host, "blobAllowed", true) && !host.blobAllowed &&
                        bytes instanceof ArrayBuffer && new Uint8Array(bytes).join() === "97,0,10,13,10,195,169"
                    "#,
                )
                .unwrap());
        });
    }

    #[test]
    fn encoding_counts_utf8_bytes_not_code_units() {
        let runtime = Runtime::new().unwrap();
        let context = Context::full(&runtime).unwrap();
        context.with(|ctx| {
            let encode = Function::new(ctx.clone(), encode).unwrap();
            let exact = "é".repeat(MAX_RESPONSE_BYTES / 2);
            let buf: ArrayBuffer = encode.call((exact.as_str(),)).unwrap();
            assert_eq!(buf.len(), MAX_RESPONSE_BYTES);
            drop(buf);
            assert!(encode.call::<_, ()>((exact + "x",)).is_err());
            assert!(ctx.catch().is_error());
        });
    }
}
