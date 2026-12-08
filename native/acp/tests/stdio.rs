//! Exercise real pipes and environment isolation; no provider credentials, network or installed agy.
#![cfg(unix)]
use std::{
    fs,
    io::Write,
    os::unix::fs::PermissionsExt,
    process::{Command, Stdio},
    time::{SystemTime, UNIX_EPOCH},
};

#[test]
fn only_fixed_flags_private_home_and_complete_answer_cross_process_boundary() {
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("acp-test-{}-{stamp}", std::process::id()));
    fs::create_dir(&dir).unwrap();
    let dir = dir.canonicalize().unwrap(); // macOS temp_dir may traverse /var -> /private/var.
    let agent = dir.join("test agent");
    fs::write(&agent, r##"#!/bin/sh
set -eu
[ "$#" -eq 5 ] && [ "$1" = acp ] && [ "$2" = --sandbox ] && [ "$3" = --disable-telemetry ] && [ "$4" = --log-file ] && [ "$5" = /dev/null ] || exit 9
[ "$HOME" = "$PWD" ] && [ -z "${GH_TOKEN+x}" ] && [ -z "${GEMINI_API_KEY+x}" ] || exit 10
IFS= read -r m
printf '%s\n' '{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":1,"agentCapabilities":{},"authMethods":[]}}'
IFS= read -r m
printf '%s\n' '{"jsonrpc":"2.0","id":2,"result":{"sessionId":"demo"}}'
IFS= read -r m
case "$m" in *session/prompt*'two words'*) ;; *) exit 11 ;; esac
printf '%s\n' 'sensitive upstream diagnostic' >&2
printf '%s\n' '{"jsonrpc":"2.0","method":"session/update","params":{"sessionId":"demo","update":{"sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"complete"}}}}' '{"jsonrpc":"2.0","id":3,"result":{"stopReason":"end_turn"}}'
"##).unwrap();
    fs::set_permissions(&agent, fs::Permissions::from_mode(0o700)).unwrap();
    let mut bridge = Command::new(env!("CARGO_BIN_EXE_agenmini-acp"))
        .current_dir(&dir)
        .env_clear()
        .env("AGEN_AGY_BIN", &agent)
        .env("AGEN_AGY_HOME", &dir)
        .env("GH_TOKEN", "unrelated")
        .env("GEMINI_API_KEY", "ambient")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    bridge
        .stdin
        .take()
        .unwrap()
        .write_all(b"two words")
        .unwrap();
    let out = bridge.wait_with_output().unwrap();
    fs::remove_dir_all(dir).unwrap();
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    assert_eq!(out.stdout, b"complete");
    assert!(out.stderr.is_empty());
}
