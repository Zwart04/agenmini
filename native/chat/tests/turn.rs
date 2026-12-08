use agenmini_chat::{infer, Turn};
use serde_json::{json, Value};

fn base(messages: Value) -> Value {
    json!({"address":"127.0.0.1:1","model":"mini","capacity":256,"max_tokens":128,"messages":messages})
}

#[test]
fn invalid_turns_fail_before_transport() {
    let user = json!({"role":"user","content":"hello"});
    for (field, invalid) in [
        ("address", json!("192.0.2.1:1")),
        ("address", json!("127.0.0.1:0")),
        ("model", json!(" \t")),
        ("max_tokens", json!(0)),
        ("max_tokens", json!(256)),
        ("messages", json!([])),
        ("messages", json!([{"role":"user","content":" "}])),
        (
            "messages",
            json!([user, {"role":"system","content":"late"},user]),
        ),
        ("messages", json!([user, user, user])),
        ("messages", json!([{"role":"tool","content":"output"},user])),
        (
            "messages",
            json!([{"role":"user","content":"語".repeat(32)}]),
        ),
    ] {
        let mut value = base(json!([user]));
        value[field] = invalid;
        let err = infer(serde_json::from_value(value).unwrap()).unwrap_err();
        assert!(
            !err.message.contains("koneksi"),
            "unexpected network attempt: {field}"
        );
        assert!(err.stats.is_none());
    }
    let input = base(json!([{"role":"assistant","content":"ask","tool_calls":[]},user]));
    assert!(serde_json::from_value::<Turn>(input).is_err());
}
