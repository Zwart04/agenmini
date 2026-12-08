use super::protocol::{turn, AUTH};
use serde_json::{json, Value};
use std::io::Cursor;

fn frame(m: Value) -> String {
    let mut obj = m;
    obj["jsonrpc"] = "2.0".into();
    obj.to_string() + "\n"
}

fn reply(id: u32, result: Value) -> String {
    frame(json!({"id":id,"result":result}))
}
fn init() -> String {
    reply(
        1,
        json!({"protocolVersion":1,"agentCapabilities":{},"authMethods":[{"id":"gemini-api-key"}]}),
    )
}
fn update(sid: &str, kind: &str, text: &str) -> String {
    frame(
        json!({"method":"session/update","params":{"sessionId":sid,"update":{"sessionUpdate":kind,"content":{"type":"text","text":text}}}}),
    )
}
fn request(method: &str, id: &str, params: Value) -> String {
    frame(json!({"method":method,"id":id,"params":params}))
}

#[test]
fn text_only_turn_denies_permissions_and_never_services_tools() {
    let mut input = init() + &reply(2, json!({})) + &reply(3, json!({"sessionId":"private"}));
    input += &request(
        "session/request_permission",
        "permission",
        json!({"sessionId":"private","options":[{"kind":"allow_once","optionId":"allow"},{"kind":"reject_once","optionId":"no"}]}),
    );
    input += &request(
        "session/request_permission",
        "no-deny",
        json!({"sessionId":"private","options":[{"kind":"allow_always","optionId":"yes"}]}),
    );
    input += &request("fs/read_text_file", "fs", json!({"path":"/private"}));
    input += &request(
        "terminal/create",
        "terminal",
        json!({"command":"untrusted"}),
    );
    input += &update("private", "agent_thought_chunk", "private thought");
    input += &update("private", "user_message_chunk", "user echo");
    input += &update("private", "agent_message_chunk", "hello");
    input += &update("private", "agent_message_chunk", " café secret");
    input += &reply(4, json!({"stopReason":"end_turn"}));
    let mut sent = Vec::new();
    assert_eq!(
        turn(
            Cursor::new(input),
            &mut sent,
            "/work",
            "text\nonly",
            Some("secret")
        )
        .unwrap(),
        "hello café *"
    );
    let wire = String::from_utf8(sent).unwrap();
    assert!(!wire.contains("secret"));
    let msgs: Vec<Value> = wire
        .lines()
        .map(|l| serde_json::from_str(l).unwrap())
        .collect();
    assert_eq!(msgs[0]["params"]["clientCapabilities"], json!({}));
    assert_eq!(msgs[1]["params"], json!({"methodId":"gemini-api-key"}));
    assert_eq!(msgs[2]["params"], json!({"cwd":"/work","mcpServers":[]}));
    assert_eq!(
        msgs[3]["params"],
        json!({"sessionId":"private","prompt":[{"type":"text","text":"text\nonly"}]})
    );
    assert_eq!(
        msgs[4]["result"]["outcome"],
        json!({"outcome":"selected","optionId":"no"})
    );
    assert_eq!(msgs[5]["result"]["outcome"], json!({"outcome":"cancelled"}));
    for m in &msgs[6..] {
        assert_eq!(m["error"]["code"], -32601);
    }
}

#[test]
fn rejects_cross_session_partial_and_oversized_output() {
    let start = init() + &reply(2, json!({"sessionId":"a"}));
    let text = update("a", "agent_message_chunk", "partial");
    for bad in [
        update("b", "agent_message_chunk", "other chat"),
        text.clone() + &reply(3, json!({"stopReason":"cancelled"})),
        text.clone() + &reply(99, json!({"stopReason":"end_turn"})),
        text,
        update("a", "agent_message_chunk", &"a".repeat(256 * 1024 + 1)),
        "x".repeat(512 * 1024 + 1),
        reply(3, json!({"stopReason":"end_turn"})),
    ] {
        assert!(turn(
            Cursor::new(start.clone() + &bad),
            Vec::new(),
            "/work",
            "hi",
            None
        )
        .is_err());
    }
    let no_auth =
        init() + &frame(json!({"id":2,"error":{"code":-32000,"message":"sensitive contents"}}));
    assert_eq!(
        turn(Cursor::new(no_auth), Vec::new(), "/work", "hi", None),
        Err(AUTH)
    );
    assert!(turn(
        Cursor::new(reply(1, json!({"protocolVersion":2}))),
        Vec::new(),
        "/work",
        "hi",
        None
    )
    .is_err());
}

#[test]
fn blocked_io_cannot_extend_deadline() {
    use std::{
        sync::mpsc,
        time::{Duration, Instant},
    };
    let (release, blocked) = mpsc::channel::<()>();
    let result = super::bounded(Instant::now() + Duration::from_millis(5), move || {
        let _ = blocked.recv();
        Ok(())
    });
    drop(release);
    assert_eq!(result, Err(super::TIMEOUT));
}
