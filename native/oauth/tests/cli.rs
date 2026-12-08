use std::process::{Command, Stdio};

#[test]
fn credentials_are_not_cli_options_and_never_echoed() {
    let result = Command::new(env!("CARGO_BIN_EXE_agenmini-oauth"))
        .args(["chat", "--token", "private-value-for-test"])
        .output()
        .unwrap();
    assert!(!result.status.success());
    assert!(result.stdout.is_empty());
    assert!(!String::from_utf8_lossy(&result.stderr).contains("private-value-for-test"));
}

#[test]
fn redirected_session_does_not_start_auth() {
    let result = Command::new(env!("CARGO_BIN_EXE_agenmini-oauth"))
        .args(["chat", "--model", "openrouter/free"])
        .stdin(Stdio::null())
        .output()
        .unwrap();
    assert!(!result.status.success());
    assert!(String::from_utf8_lossy(&result.stderr).contains("Interactive terminal required"));
}

#[test]
fn bridge_flushes_url_before_input_and_fails_silently_on_bad_grant() {
    use std::io::{BufRead, BufReader, Write};
    let mut child = Command::new(env!("CARGO_BIN_EXE_agenmini-oauth"))
        .arg("web-login")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut url = String::new();
    let mut output = BufReader::new(child.stdout.take().unwrap());
    output.read_line(&mut url).unwrap();
    let record: serde_json::Value = serde_json::from_str(&url).unwrap();
    assert!(record["url"]
        .as_str()
        .unwrap()
        .starts_with("https://openrouter.ai/auth?"));
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"not-json\n")
        .unwrap();
    let result = child.wait_with_output().unwrap();
    assert!(!result.status.success());
    assert!(result.stderr.is_empty());
    assert!(output.fill_buf().unwrap().is_empty());
}

#[test]
fn bridge_refuses_non_pipe_stdout() {
    let result = Command::new(env!("CARGO_BIN_EXE_agenmini-oauth"))
        .arg("web-login")
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .output()
        .unwrap();
    assert!(!result.status.success());
    assert!(result.stderr.is_empty());
}
