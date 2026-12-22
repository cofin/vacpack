package main

import (
	"errors"
	"fmt"
	"unicode/utf16"
	"unicode/utf8"
)

const maxJSONDepth = 32

type jsonParser struct {
	data  []byte
	pos   int
	depth int
}

func decodeLaunchConfig(data []byte) (launchConfig, error) {
	var cfg launchConfig
	if !utf8.Valid(data) {
		return cfg, errors.New("invalid UTF-8 in launch config JSON")
	}
	p := jsonParser{data: data}
	p.skipWS()
	if p.pos >= len(p.data) || p.data[p.pos] != '{' {
		return cfg, errors.New("launch config JSON must be an object")
	}
	if err := p.parseConfigObject(&cfg); err != nil {
		return cfg, err
	}
	p.skipWS()
	if p.pos != len(p.data) {
		return cfg, fmt.Errorf("unexpected trailing data at offset %d", p.pos)
	}
	return cfg, nil
}

func (p *jsonParser) enterContainer() error {
	p.depth++
	if p.depth > maxJSONDepth {
		return fmt.Errorf("JSON nesting depth exceeds %d", maxJSONDepth)
	}
	return nil
}

func (p *jsonParser) leaveContainer() {
	p.depth--
}

func (p *jsonParser) skipWS() {
	for p.pos < len(p.data) {
		switch p.data[p.pos] {
		case ' ', '\t', '\r', '\n':
			p.pos++
		default:
			return
		}
	}
}

func (p *jsonParser) consumeLiteral(lit string) bool {
	if len(p.data)-p.pos < len(lit) {
		return false
	}
	for i := 0; i < len(lit); i++ {
		if p.data[p.pos+i] != lit[i] {
			return false
		}
	}
	p.pos += len(lit)
	return true
}

func (p *jsonParser) parseConfigObject(cfg *launchConfig) error {
	if err := p.enterContainer(); err != nil {
		return err
	}
	defer p.leaveContainer()

	p.pos++
	p.skipWS()
	if p.pos < len(p.data) && p.data[p.pos] == '}' {
		p.pos++
		return nil
	}

	for {
		key, err := p.parseString()
		if err != nil {
			return fmt.Errorf("object key: %w", err)
		}
		p.skipWS()
		if p.pos >= len(p.data) || p.data[p.pos] != ':' {
			return fmt.Errorf("expected ':' after key %q at offset %d", key, p.pos)
		}
		p.pos++
		p.skipWS()

		if err := p.parseConfigField(cfg, key); err != nil {
			return fmt.Errorf("field %q: %w", key, err)
		}

		p.skipWS()
		if p.pos >= len(p.data) {
			return errors.New("unterminated JSON object")
		}
		if p.data[p.pos] == '}' {
			p.pos++
			return nil
		}
		if p.data[p.pos] != ',' {
			return fmt.Errorf("expected ',' or '}' at offset %d", p.pos)
		}
		p.pos++
		p.skipWS()
	}
}

func (p *jsonParser) parseConfigField(cfg *launchConfig, key string) error {
	switch key {
	case "app_name":
		return p.parseStringField(&cfg.AppName)
	case "python_module":
		return p.parseStringField(&cfg.PythonModule)
	case "entry_point":
		return p.parseStringField(&cfg.EntryPoint)
	case "python_minor":
		return p.parseStringField(&cfg.PythonMinor)
	case "env_prefix":
		return p.parseStringField(&cfg.EnvPrefix)
	case "python_relpath":
		return p.parseStringField(&cfg.PythonRelpath)
	case "extension_subdir":
		return p.parseStringField(&cfg.ExtensionSubdir)
	case "path_prepend":
		return p.parseStringSliceField(&cfg.PathPrepend)
	case "env":
		return p.parseStringMapField(&cfg.Env)
	case "python_script":
		return p.parseStringField(&cfg.PythonScript)
	case "exec_relpath":
		return p.parseStringField(&cfg.ExecRelpath)
	case "working_dir":
		return p.parseStringField(&cfg.WorkingDir)
	case "python_path":
		return p.parseStringSliceField(&cfg.PythonPath)
	default:
		return p.skipValue()
	}
}

func (p *jsonParser) parseStringField(dst *string) error {
	if p.consumeLiteral("null") {
		return nil
	}
	s, err := p.parseString()
	if err != nil {
		return err
	}
	*dst = s
	return nil
}

func (p *jsonParser) parseStringSliceField(dst *[]string) error {
	if p.consumeLiteral("null") {
		*dst = nil
		return nil
	}
	if p.pos >= len(p.data) || p.data[p.pos] != '[' {
		return fmt.Errorf("expected array or null at offset %d", p.pos)
	}
	if err := p.enterContainer(); err != nil {
		return err
	}
	defer p.leaveContainer()

	p.pos++
	p.skipWS()
	out := make([]string, 0)
	if p.pos < len(p.data) && p.data[p.pos] == ']' {
		p.pos++
		*dst = out
		return nil
	}

	for {
		item, err := p.parseString()
		if err != nil {
			return fmt.Errorf("array element: %w", err)
		}
		out = append(out, item)
		p.skipWS()
		if p.pos >= len(p.data) {
			return errors.New("unterminated JSON array")
		}
		if p.data[p.pos] == ']' {
			p.pos++
			*dst = out
			return nil
		}
		if p.data[p.pos] != ',' {
			return fmt.Errorf("expected ',' or ']' at offset %d", p.pos)
		}
		p.pos++
		p.skipWS()
	}
}

func (p *jsonParser) parseStringMapField(dst *map[string]string) error {
	if p.consumeLiteral("null") {
		*dst = nil
		return nil
	}
	if p.pos >= len(p.data) || p.data[p.pos] != '{' {
		return fmt.Errorf("expected object or null at offset %d", p.pos)
	}
	if err := p.enterContainer(); err != nil {
		return err
	}
	defer p.leaveContainer()

	p.pos++
	p.skipWS()
	out := make(map[string]string)
	if p.pos < len(p.data) && p.data[p.pos] == '}' {
		p.pos++
		*dst = out
		return nil
	}

	for {
		k, err := p.parseString()
		if err != nil {
			return fmt.Errorf("map key: %w", err)
		}
		p.skipWS()
		if p.pos >= len(p.data) || p.data[p.pos] != ':' {
			return fmt.Errorf("expected ':' after map key %q at offset %d", k, p.pos)
		}
		p.pos++
		p.skipWS()
		v, err := p.parseString()
		if err != nil {
			return fmt.Errorf("map value for %q: %w", k, err)
		}
		out[k] = v
		p.skipWS()
		if p.pos >= len(p.data) {
			return errors.New("unterminated JSON object")
		}
		if p.data[p.pos] == '}' {
			p.pos++
			*dst = out
			return nil
		}
		if p.data[p.pos] != ',' {
			return fmt.Errorf("expected ',' or '}' at offset %d", p.pos)
		}
		p.pos++
		p.skipWS()
	}
}

func (p *jsonParser) parseString() (string, error) {
	if p.pos >= len(p.data) || p.data[p.pos] != '"' {
		return "", fmt.Errorf("expected string at offset %d", p.pos)
	}
	p.pos++
	start := p.pos
	var buf []byte

	for p.pos < len(p.data) {
		b := p.data[p.pos]
		if b == '"' {
			if buf == nil {
				s := string(p.data[start:p.pos])
				p.pos++
				return s, nil
			}
			p.pos++
			return string(buf), nil
		}
		if b < 0x20 {
			return "", fmt.Errorf("unescaped control character 0x%02x at offset %d", b, p.pos)
		}
		if b == '\\' {
			if buf == nil {
				buf = append(buf, p.data[start:p.pos]...)
			}
			p.pos++
			if p.pos >= len(p.data) {
				return "", errors.New("unterminated escape sequence")
			}
			esc := p.data[p.pos]
			p.pos++
			switch esc {
			case '"', '\\', '/':
				buf = append(buf, esc)
			case 'b':
				buf = append(buf, '\b')
			case 'f':
				buf = append(buf, '\f')
			case 'n':
				buf = append(buf, '\n')
			case 'r':
				buf = append(buf, '\r')
			case 't':
				buf = append(buf, '\t')
			case 'u':
				r, err := p.parseUnicodeEscape()
				if err != nil {
					return "", err
				}
				buf = utf8.AppendRune(buf, r)
			default:
				return "", fmt.Errorf("invalid escape sequence \\%c at offset %d", esc, p.pos-1)
			}
			continue
		}
		if buf != nil {
			buf = append(buf, b)
		}
		p.pos++
	}
	return "", errors.New("unterminated JSON string")
}

func (p *jsonParser) parseUnicodeEscape() (rune, error) {
	r1, err := p.parseHex4()
	if err != nil {
		return 0, err
	}
	if !utf16.IsSurrogate(r1) {
		return r1, nil
	}
	if r1 >= 0xDC00 {
		return 0, fmt.Errorf("invalid lone low UTF-16 surrogate 0x%04x", r1)
	}
	if len(p.data)-p.pos < 2 || p.data[p.pos] != '\\' || p.data[p.pos+1] != 'u' {
		return 0, fmt.Errorf("invalid lone high UTF-16 surrogate 0x%04x", r1)
	}
	p.pos += 2
	r2, err := p.parseHex4()
	if err != nil {
		return 0, err
	}
	if r2 < 0xDC00 || r2 > 0xDFFF {
		return 0, fmt.Errorf("invalid low UTF-16 surrogate 0x%04x after 0x%04x", r2, r1)
	}
	return utf16.DecodeRune(r1, r2), nil
}

func (p *jsonParser) parseHex4() (rune, error) {
	if len(p.data)-p.pos < 4 {
		return 0, errors.New("truncated \\uXXXX escape")
	}
	var val rune
	for i := 0; i < 4; i++ {
		b := p.data[p.pos+i]
		var digit rune
		switch {
		case b >= '0' && b <= '9':
			digit = rune(b - '0')
		case b >= 'a' && b <= 'f':
			digit = rune(b-'a') + 10
		case b >= 'A' && b <= 'F':
			digit = rune(b-'A') + 10
		default:
			return 0, fmt.Errorf("invalid hex digit %q in \\uXXXX escape", b)
		}
		val = (val << 4) | digit
	}
	p.pos += 4
	return val, nil
}

func (p *jsonParser) skipValue() error {
	if p.pos >= len(p.data) {
		return errors.New("unexpected end of JSON input")
	}
	switch p.data[p.pos] {
	case '"':
		_, err := p.parseString()
		return err
	case '{':
		return p.skipObject()
	case '[':
		return p.skipArray()
	case 't':
		if !p.consumeLiteral("true") {
			return fmt.Errorf("invalid literal at offset %d", p.pos)
		}
		return nil
	case 'f':
		if !p.consumeLiteral("false") {
			return fmt.Errorf("invalid literal at offset %d", p.pos)
		}
		return nil
	case 'n':
		if !p.consumeLiteral("null") {
			return fmt.Errorf("invalid literal at offset %d", p.pos)
		}
		return nil
	case '-', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9':
		return p.skipNumber()
	default:
		return fmt.Errorf("unexpected character %q at offset %d", p.data[p.pos], p.pos)
	}
}

func (p *jsonParser) skipObject() error {
	if err := p.enterContainer(); err != nil {
		return err
	}
	defer p.leaveContainer()

	p.pos++
	p.skipWS()
	if p.pos < len(p.data) && p.data[p.pos] == '}' {
		p.pos++
		return nil
	}

	for {
		if _, err := p.parseString(); err != nil {
			return err
		}
		p.skipWS()
		if p.pos >= len(p.data) || p.data[p.pos] != ':' {
			return fmt.Errorf("expected ':' at offset %d", p.pos)
		}
		p.pos++
		p.skipWS()
		if err := p.skipValue(); err != nil {
			return err
		}
		p.skipWS()
		if p.pos >= len(p.data) {
			return errors.New("unterminated JSON object")
		}
		if p.data[p.pos] == '}' {
			p.pos++
			return nil
		}
		if p.data[p.pos] != ',' {
			return fmt.Errorf("expected ',' or '}' at offset %d", p.pos)
		}
		p.pos++
		p.skipWS()
	}
}

func (p *jsonParser) skipArray() error {
	if err := p.enterContainer(); err != nil {
		return err
	}
	defer p.leaveContainer()

	p.pos++
	p.skipWS()
	if p.pos < len(p.data) && p.data[p.pos] == ']' {
		p.pos++
		return nil
	}

	for {
		if err := p.skipValue(); err != nil {
			return err
		}
		p.skipWS()
		if p.pos >= len(p.data) {
			return errors.New("unterminated JSON array")
		}
		if p.data[p.pos] == ']' {
			p.pos++
			return nil
		}
		if p.data[p.pos] != ',' {
			return fmt.Errorf("expected ',' or ']' at offset %d", p.pos)
		}
		p.pos++
		p.skipWS()
	}
}

func (p *jsonParser) skipNumber() error {
	if p.data[p.pos] == '-' {
		p.pos++
		if p.pos >= len(p.data) {
			return errors.New("invalid JSON number")
		}
	}
	if p.data[p.pos] == '0' {
		p.pos++
		if p.pos < len(p.data) && p.data[p.pos] >= '0' && p.data[p.pos] <= '9' {
			return fmt.Errorf("leading zero in JSON number at offset %d", p.pos)
		}
	} else if p.data[p.pos] >= '1' && p.data[p.pos] <= '9' {
		p.pos++
		for p.pos < len(p.data) && p.data[p.pos] >= '0' && p.data[p.pos] <= '9' {
			p.pos++
		}
	} else {
		return fmt.Errorf("invalid JSON number at offset %d", p.pos)
	}

	if p.pos < len(p.data) && p.data[p.pos] == '.' {
		p.pos++
		if p.pos >= len(p.data) || p.data[p.pos] < '0' || p.data[p.pos] > '9' {
			return fmt.Errorf("missing fraction digits in JSON number at offset %d", p.pos)
		}
		for p.pos < len(p.data) && p.data[p.pos] >= '0' && p.data[p.pos] <= '9' {
			p.pos++
		}
	}

	if p.pos < len(p.data) && (p.data[p.pos] == 'e' || p.data[p.pos] == 'E') {
		p.pos++
		if p.pos < len(p.data) && (p.data[p.pos] == '+' || p.data[p.pos] == '-') {
			p.pos++
		}
		if p.pos >= len(p.data) || p.data[p.pos] < '0' || p.data[p.pos] > '9' {
			return fmt.Errorf("missing exponent digits in JSON number at offset %d", p.pos)
		}
		for p.pos < len(p.data) && p.data[p.pos] >= '0' && p.data[p.pos] <= '9' {
			p.pos++
		}
	}
	return nil
}
