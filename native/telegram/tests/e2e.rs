//! Worker protocol tests never contact Telegram or need a configurable endpoint.
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::io::Write;
use std::process::{Command, Output, Stdio};

const BIN: &str = env!("CARGO_BIN_EXE_agenmini-telegram");
const TOKEN: &str = "123456:test_token";

fn run(input: impl AsRef<[u8]>) -> Output {
    let mut child = Command::new(BIN)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(input.as_ref())
        .unwrap();
    child.wait_with_output().unwrap()
}

#[test]
fn help_exits_zero_with_the_binary_name() {
    let output = Command::new(BIN).arg("--help").output().unwrap();
    assert!(output.status.success());
    assert!(String::from_utf8_lossy(&output.stdout).contains("agenmini-telegram"));
}

#[test]
fn refuses_bad_handshakes_without_echoing_credentials() {
    for handshake in [
        json!({"token": "invalid-secret"}),
        json!({"token": TOKEN, "base": "http://127.0.0.1"}),
        json!({"token": TOKEN, "padding": "x".repeat(1024)}),
    ] {
        let out = run(format!("{handshake}\n"));
        assert!(!out.status.success());
        for stream in [&out.stdout, &out.stderr] {
            let text = String::from_utf8_lossy(stream);
            assert!(!text.contains(handshake["token"].as_str().unwrap()));
            assert!(!text.contains("\"ready\":true"));
        }
    }
}

#[test]
fn correlates_rejections_and_accepts_further_requests() {
    let input = format!(
        "{}\n{}\n{}\n{}\n",
        json!({"token": TOKEN}),
        json!({"id": 3, "method": "deleteWebhook"}),
        json!({"id": 2, "method": "upload", "params": {"kind":"video"}}),
        json!({"id": 1, "method": "getMe", "extra": "invalid"})
    );
    let out = run(input);
    assert!(out.status.success());
    let mut lines = out
        .stdout
        .split(|&b| b == b'\n')
        .filter(|line| !line.is_empty())
        .map(|line| serde_json::from_slice::<Value>(line).unwrap());
    assert_eq!(lines.next(), Some(json!({"ready":true})));
    let result: BTreeMap<_, _> = lines
        .map(|v| (v["id"].as_u64().unwrap(), v["ok"].as_bool().unwrap()))
        .collect();
    assert_eq!(result, BTreeMap::from([(1, false), (2, false), (3, false)]));
}

#[test]
fn truncated_frame_is_not_dispatched() {
    let out = run(format!(
        "{}\n{}",
        json!({"token":TOKEN}),
        json!({"id":1, "method":"unknown"})
    ));
    assert!(!out.status.success());
    assert_eq!(
        serde_json::from_slice::<Value>(&out.stdout).unwrap(),
        json!({"ready":true})
    );
}
