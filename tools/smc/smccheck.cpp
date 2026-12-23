// Parse files with SourceMod's SMC parser (smc_parser.cpp: SourceMod's own code) the way the
// servers read them: SMCParser.ParseFile, which FF2's ConfigMap uses. For each file that fails,
// print "FILE:LINE:COLUMN: message" and exit 1.
//
// --stripper: also the Stripper plugin's own rules (sourcemod-plugins-general/stripper.sp,
// Config_NewSection/KeyValue/EndSection), which it logs as errors or follows silently: only
// filter:/remove:, add: and modify: blocks, none inside another; in modify: only match:,
// replace:, delete:, insert:; an add: block needs a classname (it is skipped: one without would
// crash the server); a key or value outside any block is ignored; keys and values are cut at
// 255 bytes (PLATFORM_MAX_PATH).
//
// --dump: print what the parse produced (sections, keys and values, section ends), one per
// line, for tools/fmt.py to compare a file before and after formatting; problems go to stderr.
// Exit: 0 fine, 1 problems found (the parse went through), 2 a parse error.
//
// A quote not closed on its line is no error to SMC: it ends the string at the line end and
// keeps the quote in it (key "b", value "1 for: "b" "1). That is reported too: a key, value or
// section name that starts with a quote. So that an escaped quote (\") at the start of a
// value is not taken for one, each quote after a backslash is swapped for a byte SMC keeps as it
// is (an unknown escape) before parsing; parse errors and their lines and columns stay SMC's own.
#include <string>
#include <vector>
#include <strings.h>
#include "smc_parser.cpp"

// As TextParsers.cpp's RawStreamReader
struct RawStream { const char *stream; size_t length; size_t pos; };
static bool RawStreamReader(void *stream, char *buffer, size_t maxlength, unsigned int *read)
{
	RawStream *rs = (RawStream *)stream;
	if (rs->pos >= rs->length)
		return false;
	size_t remaining = rs->length - rs->pos;
	if (remaining > maxlength) remaining = maxlength;
	memcpy(buffer, &rs->stream[rs->pos], remaining);
	rs->pos += remaining;
	*read = (unsigned int)remaining;
	return (rs->pos <= rs->length);
}

static bool ReadFile(const char *path, std::string &out)
{
	FILE *fp = fopen(path, "rb");
	if (!fp) return false;
	char buf[65536];
	size_t n;
	while ((n = fread(buf, 1, sizeof(buf), fp)) > 0) out.append(buf, n);
	bool ok = !ferror(fp);
	fclose(fp);
	return ok;
}

// A quote right after a backslash -> \x01. SMC's own rule: such a quote never ends a string,
// even after an escaped backslash ("x\\" does not close), so the parse is the same.
static void MaskQuoteEscapes(std::string &s)
{
	for (size_t i = 1; i < s.size(); i++)
		if (s[i] == '"' && s[i - 1] == '\\')
			s[i] = '\x01';
}

static bool g_dump = false;
static void Dump(char kind, const char *a, const char *b = nullptr)
{
	if (!g_dump) return;
	std::string line(1, kind);
	for (const char *s : {a, b}) {
		if (!s) continue;
		line += '\t';
		for (const char *c = s; *c; c++) {   // one line per event: control bytes escaped
			if ((unsigned char)*c < 0x20 || *c == '\\') { char e[8]; snprintf(e, sizeof e, "\\x%02x", (unsigned char)*c); line += e; }
			else line += *c;
		}
	}
	puts(line.c_str());
}

struct Problem { unsigned int line; std::string msg; };

struct Listener : ITextListener_SMC {
	std::vector<Problem> problems;
	bool unclosed_seen = false;
	void Report(const SMCStates *states, const std::string &msg) { problems.push_back({states->line, msg}); }
	void Check(const SMCStates *states, const char *s, const char *what) {
		if (!unclosed_seen && s && s[0] == '"') {
			unclosed_seen = true;
			Report(states, std::string("a ") + what + "'s quote is not closed on its line (SourceMod loads it with the quote in it)");
		}
	}
	SMCResult ReadSMC_NewSection(const SMCStates *states, const char *name) override {
		Check(states, name, "section name");
		Dump('{', name);
		return SMCResult_Continue;
	}
	SMCResult ReadSMC_KeyValue(const SMCStates *states, const char *key, const char *value) override {
		Check(states, key, "key");
		Check(states, value, "value");
		Dump('=', key, value);
		return SMCResult_Continue;
	}
	SMCResult ReadSMC_LeavingSection(const SMCStates *states) override {
		Dump('}', "");
		return SMCResult_Continue;
	}
};

// stripper.sp's modes, followed as it does
struct StripperListener : Listener {
	enum Mode { None, Filter, Add, Modify } mode = None;
	enum SubMode { SubNone, Match, Replace, Delete, Insert } submode = SubNone;
	bool has_classname = false;
	int inserts = 0;
	unsigned int add_line = 0;

	void Begin(const SMCStates *states, Mode m, const char *name) {
		if (mode == Modify && m == Add)
			Report(states, std::string("'") + name + "' in a modify block starts a new add: block, dropping the modify (insert: meant?)");
		else if (mode != None)
			Report(states, std::string("'") + name + "' block inside another block: Stripper starts it anyway, dropping the outer one");
		mode = m; submode = SubNone; has_classname = false; inserts = 0; add_line = states->line;
	}
	SMCResult ReadSMC_NewSection(const SMCStates *states, const char *name) override {
		Listener::ReadSMC_NewSection(states, name);
		if (!strcasecmp(name, "filter:") || !strcasecmp(name, "remove:")) Begin(states, Filter, name);
		else if (!strcasecmp(name, "add:")) Begin(states, Add, name);
		else if (!strcasecmp(name, "modify:")) Begin(states, Modify, name);
		else if (mode == Modify) {
			if (!strcasecmp(name, "match:")) submode = Match;
			else if (!strcasecmp(name, "replace:")) submode = Replace;
			else if (!strcasecmp(name, "delete:")) submode = Delete;
			else if (!strcasecmp(name, "insert:")) submode = Insert;
			else Report(states, std::string("invalid section '") + name + "' in a modify block (match:, replace:, delete: or insert:)");
		}
		else Report(states, std::string("invalid section name '") + name + "' (filter:, remove:, add: or modify:)");
		return SMCResult_Continue;
	}
	SMCResult ReadSMC_KeyValue(const SMCStates *states, const char *key, const char *value) override {
		Listener::ReadSMC_KeyValue(states, key, value);
		if (strlen(key) > 255 || strlen(value) > 255)
			Report(states, std::string("'") + std::string(key).substr(0, 40) + "': longer than 255 bytes, Stripper cuts it there");
		if (mode == None)
			Report(states, std::string("'") + key + "' outside any block: Stripper ignores it");
		else if (mode == Add) {
			if (!strcasecmp(key, "classname") && strlen(value) > 2) has_classname = true;
			inserts++;
		}
		return SMCResult_Continue;
	}
	SMCResult ReadSMC_LeavingSection(const SMCStates *states) override {
		Listener::ReadSMC_LeavingSection(states);
		if (mode == Add) {
			if (inserts > 0 && !has_classname) {
				SMCStates at = { add_line, 0 };
				Report(&at, "add: block with no classname: Stripper skips it (one without would crash the server)");
			}
			mode = None;
		} else if (mode == Modify) {
			if (submode != SubNone) { submode = SubNone; return SMCResult_Continue; }
			mode = None;
		} else if (mode == Filter) {
			mode = None;
		}
		return SMCResult_Continue;
	}
};

int main(int argc, char **argv)
{
	int bad = 0;
	bool stripper = false;
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--stripper")) { stripper = true; continue; }
		if (!strcmp(argv[i], "--dump")) { g_dump = true; continue; }
		std::string text;
		if (!ReadFile(argv[i], text)) { printf("%s:0:0: cannot open the file\n", argv[i]); bad = 1; continue; }
		MaskQuoteEscapes(text);
		RawStream rs = { text.data(), text.size(), 0 };
		Listener plain;
		StripperListener strip;
		Listener &listener = stripper ? strip : plain;
		SMCStates states = {0, 0};
		SMCError err = ParseStream_SMC(&rs, RawStreamReader, &listener, &states);
		if (err != SMCError_Okay) {
			const char *msg = GetSMCErrorString(err);
			fprintf(g_dump ? stderr : stdout, "%s:%u:%u: %s\n", argv[i], states.line, states.col, msg ? msg : "unknown error");
			bad = 2;
			continue;
		}
		for (const Problem &p : listener.problems) {
			fprintf(g_dump ? stderr : stdout, "%s:%u:0: %s\n", argv[i], p.line, p.msg.c_str());
			if (!bad) bad = 1;
		}
	}
	return bad;
}
