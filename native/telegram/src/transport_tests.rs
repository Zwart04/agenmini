//! Intercept official requests inside the unit-test binary, before DNS or TLS.
use super::*;
use std::io::Read;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use ureq::http::Request;
use ureq::middleware::MiddlewareNext;
use ureq::SendBody;

const TOKEN: &str = "123456:test_token";

fn client(handler: impl Fn(Request<SendBody>) -> Response<Body> + Sync + Send + 'static) -> Client {
    let middleware = move |request: Request<SendBody>, _: MiddlewareNext| {
        assert_eq!(request.uri().scheme_str(), Some("https"));
        assert_eq!(request.uri().authority().unwrap(), "api.telegram.org");
        Ok(handler(request))
    };
    Client {
        token: TOKEN.into(),
        agent: Agent::config_builder()
            .middleware(middleware)
            .build()
            .into(),
    }
}

fn reply(status: u16, data: impl Into<Vec<u8>>) -> Response<Body> {
    Response::builder()
        .status(status)
        .body(Body::builder().data(data))
        .unwrap()
}

fn call(c: &Client, method: &str, params: Value) -> Result<Value, ApiError> {
    c.call(method, &RawValue::from_string(params.to_string()).unwrap())
}

#[test]
fn tls_cannot_be_downgraded_by_proxy_or_redirect() {
    let agent = agent();
    let config = agent.config();
    assert!(config.https_only());
    assert!(config.proxy().is_none());
    assert_eq!(config.max_redirects(), 0);
    let tls = config.tls_config();
    assert_eq!(tls.provider(), ureq::tls::TlsProvider::Rustls);
    assert!(matches!(tls.root_certs(), ureq::tls::RootCerts::WebPki));
    assert!(!tls.disable_verification());
}

#[test]
fn malformed_or_uncertain_mutations_never_replay() {
    let refusal = r#"{"ok":false,"error_code":429,"description":"rate limit","parameters":{"retry_after":0}}"#;
    for (status, data) in [
        (200, ""),
        (200, "{}"),
        (200, r#"{"ok":true}"#),
        (200, r#"{"ok":true,"result":null}"#),
        (200, r#"{"ok":true,"result":false}"#),
        (302, refusal),
        (200, refusal),
        (400, refusal),
        (500, refusal),
        (
            408,
            r#"{"ok":false,"error_code":408,"description":"timed out"}"#,
        ),
        (
            429,
            r#"{"ok":false,"error_code":429,"parameters":{"retry_after":0}}"#,
        ),
    ] {
        let calls = Arc::new(AtomicUsize::new(0));
        let counter = calls.clone();
        let c = client(move |_| {
            assert_eq!(counter.fetch_add(1, Ordering::Relaxed), 0, "duplicate send");
            reply(status, data)
        });
        assert!(call(&c, "sendMessage", json!({})).unwrap_err().transport);
        assert_eq!(calls.load(Ordering::Relaxed), 1);
    }
    let c = client(|_| reply(200, vec![b' '; MAX_RESPONSE + 1]));
    assert!(
        call(
            &c,
            "upload",
            json!({"kind":"photo","filename":"a","chat_id":"1","data":"eA=="})
        )
        .unwrap_err()
        .transport
    );
}

#[test]
fn provider_rejections_do_not_reflect_secrets_or_spurious_retries() {
    let c = client(|_| {
        reply(400, json!({"ok":false,"error_code":400,"description":format!("https://api.telegram.org/bot{TOKEN}/sendMessage"),"parameters":{"retry_after":0}}).to_string())
    });
    let err = call(&c, "sendMessage", json!({})).unwrap_err();
    assert!(!err.transport);
    assert_eq!(err.code, Some(400));
    assert_eq!(err.retry_after, None);
    assert!(!err.message.contains(TOKEN));
}

#[test]
fn explicit_rate_limit_can_retry_but_only_bounded_times() {
    let calls = Arc::new(AtomicUsize::new(0));
    let counter = calls.clone();
    let c = client(move |_| {
        counter.fetch_add(1, Ordering::Relaxed);
        reply(
            429,
            r#"{"ok":false,"error_code":429,"description":"limited","parameters":{"retry_after":0}}"#,
        )
    });
    assert_eq!(
        call(&c, "sendMessage", json!({})).unwrap_err().code,
        Some(429)
    );
    assert_eq!(calls.load(Ordering::Relaxed), MAX_ATTEMPTS as usize);
}

#[test]
fn round_trips_multipart_and_download() {
    let c = client(
        |request| match request.uri().path().strip_prefix(&format!("/bot{TOKEN}/")) {
            Some("sendDocument") => {
                let boundary = request.headers()["Content-Type"]
                    .to_str()
                    .unwrap()
                    .strip_prefix("multipart/form-data; boundary=")
                    .unwrap()
                    .to_owned();
                let mut body = String::new();
                request
                    .into_body()
                    .into_reader()
                    .read_to_string(&mut body)
                    .unwrap();
                assert!(body.contains("name=\"chat_id\"\r\n\r\n-42\r\n"));
                assert!(body.contains("name=\"caption\"\r\n\r\nhalo\r\n"));
                assert!(body.contains("name=\"document\"; filename=\"ab\"\r\n"));
                assert!(body.ends_with(&format!("\r\n\r\nhello\r\n--{boundary}--\r\n")));
                reply(200, r#"{"ok":true,"result":{"message_id":8}}"#)
            }
            Some("getFile") => {
                let mut body = String::new();
                request
                    .into_body()
                    .into_reader()
                    .read_to_string(&mut body)
                    .unwrap();
                assert_eq!(
                    serde_json::from_str::<Value>(&body).unwrap(),
                    json!({"file_id":"AAA"})
                );
                reply(
                    200,
                    r#"{"ok":true,"result":{"file_path":"photos/one.png"}}"#,
                )
            }
            _ => {
                assert_eq!(
                    request.uri().path(),
                    format!("/file/bot{TOKEN}/photos/one.png")
                );
                reply(200, b"PNGDATA!".as_slice())
            }
        },
    );
    let result = call(&c, "upload", json!({"kind":"document","chat_id":-42,"filename":"a\"\r\nb","caption":"halo","data":B64.encode(b"hello")})).unwrap();
    assert_eq!(result["message_id"], 8);
    let downloaded = call(&c, "download", json!({"file_id":"AAA"})).unwrap();
    assert_eq!(
        downloaded,
        json!({"data":B64.encode(b"PNGDATA!"),"file_size":8,"file_path":"photos/one.png"})
    );
}

#[test]
fn rejects_invalid_or_oversized_parts_before_sending() {
    let c = client(|_| panic!("local validation should reject this request"));
    let params = json!({"kind":"document","chat_id":1,"filename":"a","data":"eA=="});
    for (key, value) in [
        ("chat_id", json!("12a")),
        ("filename", json!("x".repeat(1025))),
        ("caption", json!("é".repeat(MAX_CAPTION + 1))),
        ("data", json!("!!!!")),
        ("parse_mode", json!("invalid")),
        ("kind", json!("video")),
    ] {
        let mut bad = params.clone();
        bad[key] = value;
        assert!(!call(&c, "upload", bad).unwrap_err().transport);
    }
    // MAX_UPLOAD+1 shares an encoded length with MAX_UPLOAD, so checking only
    // encoded length (without padding) would miss the extra decoded byte.
    let data = "A".repeat(MAX_UPLOAD.div_ceil(3) * 4);
    assert!(multipart("document", "a", "1", "", "", &data).is_err());
    let photo = &data[..MAX_PHOTO.div_ceil(3) * 4];
    assert!(multipart("photo", "a", "1", "", "", photo).is_err());
    let c = client(|r| {
        assert!(
            r.uri().path().ends_with("/getFile"),
            "oversized file should not be fetched"
        );
        reply(
            200,
            json!({"ok":true,"result":{"file_path":"a","file_size":MAX_DOWNLOAD+1}}).to_string(),
        )
    });
    assert!(call(&c, "download", json!({"file_id":"AAA"})).is_err());
}

#[test]
fn interrupted_reply_is_not_a_definitive_refusal() {
    struct Interrupted;
    impl Read for Interrupted {
        fn read(&mut self, _: &mut [u8]) -> std::io::Result<usize> {
            Err(std::io::ErrorKind::UnexpectedEof.into())
        }
    }
    let calls = Arc::new(AtomicUsize::new(0));
    let counter = calls.clone();
    let c = client(move |_| {
        assert_eq!(counter.fetch_add(1, Ordering::Relaxed), 0);
        Response::new(Body::builder().reader(Interrupted))
    });
    assert!(call(&c, "sendMessage", json!({})).unwrap_err().transport);
    assert_eq!(calls.load(Ordering::Relaxed), 1);
}

#[test]
fn streamed_download_cap_does_not_trust_file_metadata() {
    let c = client(|r| {
        if r.uri().path().ends_with("/getFile") {
            reply(
                200,
                r#"{"ok":true,"result":{"file_path":"a","file_size":1}}"#,
            )
        } else {
            Response::new(Body::builder().reader(std::io::repeat(0).take(MAX_DOWNLOAD as u64 + 1)))
        }
    });
    let err = call(&c, "download", json!({"file_id":"AAA"})).unwrap_err();
    assert!(err.message.contains("20 MiB"));
}

#[test]
fn read_only_call_can_recover_without_replaying_a_mutation() {
    let calls = AtomicUsize::new(0);
    let c = client(move |r| {
        assert!(r.uri().path().ends_with("/getUpdates"));
        match calls.fetch_add(1, Ordering::Relaxed) {
            0 => reply(503, ""),
            1 => reply(200, r#"{"ok":true,"result":[{"update_id":1}]}"#),
            _ => panic!("unexpected extra request"),
        }
    });
    assert_eq!(
        call(&c, "getUpdates", json!({"limit":8})).unwrap(),
        json!([{"update_id":1}])
    );
}
