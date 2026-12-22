package main

import (
	"bytes"
	"encoding/json"
	"reflect"
	"strings"
	"testing"
)

func TestDecodeLaunchConfigMatchesEncodingJSON(t *testing.T) {
	depth32Array := `{"app_name":"demo","unknown":` + strings.Repeat("[", 31) + `1` + strings.Repeat("]", 31) + `}`
	depth32Object := `{"app_name":"demo","unknown":` + strings.Repeat(`{"a":`, 31) + `true` + strings.Repeat("}", 31) + `}`

	cases := []struct {
		name  string
		input string
	}{
		{
			name:  "empty object",
			input: `{}`,
		},
		{
			name: "all 13 fields",
			input: `{
				"app_name": "demo",
				"python_module": "demo.cli",
				"entry_point": "demo.cli:main",
				"python_minor": "3.13",
				"env_prefix": "DEMO",
				"python_relpath": "python/bin/python3",
				"extension_subdir": "ext",
				"path_prepend": ["bin", "tools"],
				"env": {"FOO": "bar", "EMPTY": ""},
				"python_script": "run.py",
				"exec_relpath": "bin/server",
				"working_dir": "work",
				"python_path": ["lib", "vendor"]
			}`,
		},
		{
			name:  "all RFC 8259 escapes and surrogate pair",
			input: "{\"app_name\":\"a\\\"b\\\\c\\/d\\be\\ff\\ng\\rh\\ti\\u00e9\\uD83D\\uDE00\",\"env\":{\"k\":\"v\\u0041\"}}",
		},
		{
			name:  "empty collections and null fields",
			input: `{"app_name":"demo","python_module":null,"path_prepend":[],"python_path":null,"env":{}}`,
		},
		{
			name:  "duplicate keys last wins except null string",
			input: `{"app_name":"first","app_name":null,"python_module":"a","python_module":"b","path_prepend":["a"],"path_prepend":["b"]}`,
		},
		{
			name:  "unknown nested values and numbers",
			input: `{"app_name":"demo","extra":{"n1":0,"n2":-0,"n3":42,"n4":-3.14e+10,"n5":1E-2,"b1":true,"b2":false,"nil":null,"arr":[1,"two",{"three":true}]}}`,
		},
		{
			name:  "RFC 8259 whitespace",
			input: " \t\r\n { \t\r\n \"app_name\" \t\r\n : \t\r\n \"demo\" \t\r\n } \t\r\n ",
		},
		{
			name:  "utf8 literal",
			input: `{"app_name":"café","env":{"emoji":"😀"}}`,
		},
		{
			name:  "nesting depth 32 array",
			input: depth32Array,
		},
		{
			name:  "nesting depth 32 object",
			input: depth32Object,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var want launchConfig
			if err := json.Unmarshal([]byte(tc.input), &want); err != nil {
				t.Fatalf("encoding/json.Unmarshal failed unexpectedly: %v", err)
			}
			got, err := decodeLaunchConfig([]byte(tc.input))
			if err != nil {
				t.Fatalf("decodeLaunchConfig failed: %v", err)
			}
			if !reflect.DeepEqual(got, want) {
				t.Fatalf("mismatch:\n got: %#v\nwant: %#v", got, want)
			}
		})
	}
}

func TestDecodeLaunchConfigNullClearsSliceAndMap(t *testing.T) {
	raw := `{"path_prepend":["a"],"path_prepend":null,"env":{"K":"V"},"env":null}`
	got, err := decodeLaunchConfig([]byte(raw))
	if err != nil {
		t.Fatalf("decodeLaunchConfig failed: %v", err)
	}
	if got.PathPrepend != nil {
		t.Fatalf("expected nil PathPrepend, got %#v", got.PathPrepend)
	}
	if got.Env != nil {
		t.Fatalf("expected nil Env, got %#v", got.Env)
	}
}

func TestDecodeLaunchConfigRejectsInvalidInput(t *testing.T) {
	depth33Array := `{"app_name":"demo","unknown":` + strings.Repeat("[", 32) + `1` + strings.Repeat("]", 32) + `}`
	depth33Object := `{"app_name":"demo","unknown":` + strings.Repeat(`{"a":`, 32) + `true` + strings.Repeat("}", 32) + `}`

	cases := []struct {
		name  string
		input []byte
	}{
		{name: "empty", input: []byte("")},
		{name: "whitespace only", input: []byte("  \t\r\n")},
		{name: "top level null", input: []byte("null")},
		{name: "top level array", input: []byte("[]")},
		{name: "top level string", input: []byte(`"demo"`)},
		{name: "top level number", input: []byte("123")},
		{name: "top level bool", input: []byte("true")},
		{name: "non RFC whitespace", input: []byte("\f{}")},
		{name: "invalid UTF-8", input: []byte("{\"app_name\":\"\xff\"}")},
		{name: "lone high surrogate EOF", input: []byte(`{"app_name":"\uD83D"}`)},
		{name: "lone high surrogate followed by non surrogate escape", input: []byte(`{"app_name":"\uD83D\u0041"}`)},
		{name: "lone high surrogate followed by text", input: []byte(`{"app_name":"\uD83Dabc"}`)},
		{name: "lone low surrogate", input: []byte(`{"app_name":"\uDE00"}`)},
		{name: "unescaped NUL", input: []byte("{\"app_name\":\"a\x00b\"}")},
		{name: "unescaped newline", input: []byte("{\"app_name\":\"a\nb\"}")},
		{name: "unescaped control 0x1f", input: []byte("{\"app_name\":\"a\x1fb\"}")},
		{name: "invalid escape", input: []byte(`{"app_name":"\x20"}`)},
		{name: "short unicode escape", input: []byte(`{"app_name":"\u123"}`)},
		{name: "non hex unicode escape", input: []byte(`{"app_name":"\u123g"}`)},
		{name: "trailing comma object", input: []byte(`{"app_name":"demo",}`)},
		{name: "trailing comma slice", input: []byte(`{"path_prepend":["a",]}`)},
		{name: "trailing comma map", input: []byte(`{"env":{"a":"b",}}`)},
		{name: "trailing comma unknown object", input: []byte(`{"x":{"a":1,}}`)},
		{name: "trailing comma unknown array", input: []byte(`{"x":[1,]}`)},
		{name: "trailing garbage", input: []byte(`{} {}`)},
		{name: "trailing scalar", input: []byte(`{} 1`)},
		{name: "wrong type for string", input: []byte(`{"app_name":123}`)},
		{name: "wrong type for slice", input: []byte(`{"path_prepend":"bin"}`)},
		{name: "non string element in slice", input: []byte(`{"path_prepend":["bin",42]}`)},
		{name: "null element in slice", input: []byte(`{"path_prepend":[null]}`)},
		{name: "wrong type for map", input: []byte(`{"env":["a"]}`)},
		{name: "non string value in map", input: []byte(`{"env":{"K":true}}`)},
		{name: "null value in map", input: []byte(`{"env":{"K":null}}`)},
		{name: "unknown leading zero number", input: []byte(`{"x":01}`)},
		{name: "unknown negative leading zero", input: []byte(`{"x":-01}`)},
		{name: "unknown leading dot", input: []byte(`{"x":.5}`)},
		{name: "unknown trailing dot", input: []byte(`{"x":1.}`)},
		{name: "unknown empty exponent", input: []byte(`{"x":1e}`)},
		{name: "unknown sign only exponent", input: []byte(`{"x":1e+}`)},
		{name: "unknown plus prefix", input: []byte(`{"x":+1}`)},
		{name: "unknown lone minus", input: []byte(`{"x":-}`)},
		{name: "unknown bad literal", input: []byte(`{"x":tr}`)},
		{name: "nesting depth 33 array", input: []byte(depth33Array)},
		{name: "nesting depth 33 object", input: []byte(depth33Object)},
		{name: "unterminated object", input: []byte(`{"app_name":"demo"`)},
		{name: "unterminated string", input: []byte(`{"app_name":"demo}`)},
		{name: "duplicate comma", input: []byte(`{"x":[1,,2]}`)},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := decodeLaunchConfig(tc.input); err == nil {
				t.Fatalf("expected error for input %q, got nil", bytes.ToValidUTF8(tc.input, []byte("?")))
			}
		})
	}
}
