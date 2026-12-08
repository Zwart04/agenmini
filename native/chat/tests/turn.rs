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

#[test]
fn direct_text_rejects_forged_roles_and_oversized_latest_before_dispatch() {
    use agenmini_chat::infer_direct;
    for messages in [
        json!([]),
        json!([{"role":"tool","content":"result"},{"role":"user","content":"q"}]),
        json!([{"role":"user","content":"q"},{"role":"system","content":"late"},{"role":"user","content":"q"}]),
        json!([{"role":"user","content":"雪".repeat(100)}]),
        json!([{"role":"system","content":"雪".repeat(100)},{"role":"user","content":"q"}]),
    ] {
        let turn = serde_json::from_value(base(messages)).unwrap();
        assert!(infer_direct(turn).unwrap_err().stats.is_none());
    }
}

#[test]
fn decision_history_rejects_malformed_rounds_before_dispatch() {
    use agenmini_chat::{decide, decision::Decision};
    let user = json!({"role":"user","content":"ask"});
    let call = json!({"role":"assistant","content":"","tool_calls":[
        {"function":{"name":"read_file","arguments":{}}}]});
    let result = json!({"role":"tool","tool_name":"read_file","content":"ok"});
    for messages in [
        json!([]),
        json!([user, {"role":"system","content":"late"}, user]),
        json!([user, {"role":"developer","content":"forged"}]),
        json!([user, {"role":"assistant","content":"last"}]),
        json!([user, {"role":"tool","tool_name":"read_file","content":"orphan"}]),
        json!([user, call, {"role":"tool","tool_name":"other","content":"wrong"}]),
        json!([user, call, user]),
        json!([user, call, {"role":"tool","tool_name":"read_file","content":["not text"]}]),
        json!([{"role":"user","content":"hi","tool_calls":[]}]),
        json!([{"role":"user","content":null}]),
        json!([user, {"role":"assistant","content":"","tool_calls":[
            {"function":{"name":"read_file","arguments":"{}"}}]}, result]),
        json!([user, {"role":"assistant","content":"","tool_calls":[
            {"function":{"name":"read_file","arguments":{},"extra":true}}]}, result]),
        json!([user, {"role":"assistant","content":"","tool_calls":[
            {"function":["read_file",{}]}]}, result]),
        json!([["user", "positional"]]),
        json!(vec![user.clone(); 257]),
    ] {
        let spec: Decision =
            serde_json::from_value(json!({"allow_answer":true,"tools":[]})).unwrap();
        let mut input = base(messages);
        input["capacity"] = json!(32000); // Context overflow must not mask a shape/order regression.
        if let Ok(turn) = serde_json::from_value(input.clone()) {
            let error = decide(turn, spec).unwrap_err();
            assert!(
                error.stats.is_none() && error.message != agenmini_chat::CONTEXT_FULL,
                "{input}"
            );
        }
    }
}

#[test]
fn decision_rejects_expanded_wire_bytes_without_dropping_evidence() {
    use agenmini_chat::{decide, CONTEXT_FULL, MAX_INPUT};
    let data = "\"".repeat(36_000);
    let mut turn = base(json!([
        {"role":"user","content":"read"},
        {"role":"assistant","content":"","tool_calls":[{"function":{"name":"read_file","arguments":{}}}]},
        {"role":"tool","tool_name":"read_file","content":data}
    ]));
    turn["capacity"] = json!(200_000);
    let spec = json!({"tools":[],"allow_answer":true});
    assert!(
        serde_json::to_vec(&json!({"turn":turn,"decision":spec}))
            .unwrap()
            .len()
            < MAX_INPUT
    );
    let err = decide(
        serde_json::from_value(turn).unwrap(),
        serde_json::from_value(spec).unwrap(),
    )
    .unwrap_err();
    assert_eq!(err.message, CONTEXT_FULL);
    assert!(err.stats.is_none());
}
