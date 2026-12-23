**Suggesting a change?** You can do it all on github.com, no git needed: see the [guide to forking, editing and opening a pull request](https://github.com/skial-com/github-tutorial).

# Map completion

The `skialstats-map` plugin credits players with a map completion. Each mode has one file in
`map-completion/`: `ze.hjson` for zombie escape and `deathrun.hjson` for deathrun.

A map that neither fires a completion itself (next section) nor is in its mode's file gets no
completions.

## Making a map support map completion

The proper way is in the map itself: an output that runs one of the plugin's server commands.
Add it in the map's source, or in the map's stripper config if it has one.

**Deathrun:** on the end trigger (the one a runner touches at the finish), add this output to
`OnStartTouch` (or `OnPressed` for a button):

| Target | Input | Parameter | Delay | Repeats |
|---|---|---|---|---|
| `!activator` | `RunScriptCode` | ``SendToServerConsole(`sm_skialstats_dr_done ` + self.GetEntityIndex());`` | 0 | -1 |

It credits the player who touched it if they are alive on red, once per life, with the time
since their spawn.

**Zombie escape:** one output, fired once when the humans win, on the same entity that triggers
the blue `game_round_win`:

| Target | Input | Parameter | Delay | Repeats |
|---|---|---|---|---|
| `!self` | `RunScriptCode` | ``SendToServerConsole(`sm_skialstats_ze_done`);`` | 0 | 1 |

It credits every living player on blue. It counts once per blue win, so a map also listed in
`ze.hjson` is not credited twice.

The files here are for maps that have neither: no source to change and no stripper config.
For those the plugin finds the end in the map as it loads, as described below.

## Format

The file is one [HJSON](https://hjson.github.io/) object with one entry per map, keyed by the
map name (no `.bsp`). The name is case sensitive: write it exactly as the `.bsp` file is named
(`ze_DOOM_skial_3`, not `ze_doom_skial_3`). Each entry uses one of two ways to detect a
completion.

Keep the file valid HJSON: a parse error makes the plugin skip the whole file.

**Round wins** (used for zombie escape): the entry has `rounds: N`. Every Nth round a team wins
(1 = every win; 3 = the 3rd, 6th, 9th, ...), every living human on the winning team is
credited. Use it for maps that take several stages to beat. Whether a red or blue win counts is
decided by the stats backend for the mode, not here.

```hjson
ze_ratescape_sk5: {
	rounds: 3
}
```

**End trigger** (used for deathrun): any entry without `rounds`. The entry lists
key/value pairs of the map's end entity (the trigger or button a player touches when they
finish). When the map loads, every entity whose keyvalues match all the pairs gets an output added
that credits the player who touches it (`OnStartTouch`) or presses it (`OnPressed`, for a
`func_button`). The time from their spawn is recorded as their time.

```hjson
"dr_facility_v7c":
{
	classname: "trigger_once",
	origin: "-1120 -2496 -1234"
},
"dr_birmingham_b7":
{
	classname: "trigger_once",
	targetname: "EndingTrigger"
},
"dr_rayman_b4":
{
	classname: "trigger_teleport",
	hammerid: "1894"
},
```

**Note: entity lump values must always be quoted**, numbers too: `hammerid: "1894"`,
`origin: "-1120 -2496 -1234"`. Without quotes a value that looks like a number is read as one
and can change (`1.50` becomes `1.5`), and the entity no longer matches. (`rounds` is not an
entity value: it stays a bare number, `rounds: 3`.)

Matching rules:
- Each value is compared with the entity's keyvalue as text, exactly as written in the map
  (so `origin` must be the same three numbers with the same decimals). `hammerid` is the
  entity's ID in the map's source and is in the dump; use it when the end has no name and
  other entities share its classname.
- Every key needs a colon: `classname: "trigger_once"`. Without one the whole file fails to
  parse.
- `*` matches any run of characters and `?` one character: `targetname: "end_*"`;
  `parentname: "*"` means the key has to exist, whatever its value.
- An entity without one of the keys doesn't match.
- Pick pairs that match only the end. If they match nothing, nobody gets credited; if they match
  more, touching any of them counts. The server log says how many matched when the map loads:
  `[skialstats-map] <map>: injected end-trigger output on N entities`.

## Finding a map's end entity

On a test server with the map loaded, run `stripper_dump` in the server console. It writes the
map's entities to `stripper/dumps/` on that server (not committed).
Find the end trigger in the dump and copy its `classname` and `targetname`, or `origin` when it
has no name. A map's own stripper config in `stripper/maps/` can change entities, and the
plugin sees the map as stripper has changed it.

# Entwatch

`entwatch/<map>.hjson` lists a zombie escape map's items for the `ze_entwatch` plugin
(ze_public): every player sees who holds each item and its cooldown or uses left (`!entwatch` hides it).
The name is the `.bsp` name, case sensitive. A map with no file has no entwatch.

```hjson
{
  items: [
    {
      name: "Ice Materia"            // full name
      short: "Ice"                   // name on the HUD
      hammerid: 1377                 // the item's zepickup prop
      targetname: "magia_hielo_zepickup_cs_elite"   // used if no entity has the hammerid
      buttons: [
        // type 1: the button E presses (OnPressed), 2: "output" of the entity, 3/4: math_counter up/down
        // mode 0: none, 1: cooldown, 2: limited uses (maxuses, cooldown between), 3: cooldown after
        //   maxuses uses, 4: the counter's value
        { type: 1, mode: 1, hammerid: 1398, targetname: "magia_hielo_button", cooldown: 50 }
      ]
    }
  ]
}
```

To turn entwatch off for a map, put `disabled: true` at the top of its file (`items` may then
be left out). A map can also turn it off itself with the server command
`ze_map_disable_entwatch 1`, which goes back to 0 at the end of every map.

`auto: true` marks an item no CS config had (guessed from the map), `bound` one whose ids were
renumbered in the port and found again by name or position.

# Freak Fortress 2

`freak_fortress_2/` has one file per boss, plus `characters.cfg` (the boss list),
`modifiers.cfg` and `weapons_rewrite.cfg` (the weapon loadout).

# Checks

To check an HJSON file's syntax before committing, paste it into Hjson's own page:
https://hjson.github.io/try.html (it uses Hjson's JavaScript parser, which agrees with the
servers' on ordinary mistakes).

Every pull request that touches an `.hjson` file, `freak_fortress_2/` or `stripper/` is checked
automatically, the way the servers read the files:

- `.hjson` files: HJSON syntax; the files in `entwatch/` also the layout shown above.
- `freak_fortress_2/*.cfg`: an unclosed or extra brace, stray words on a line, a quote not closed
  on its line (the server would load it without an error, with the rest of the line in the value).
- `stripper/*.cfg`: the same, plus Stripper's rules: only `filter:`/`remove:`, `add:` and
  `modify:` blocks, none inside another; in `modify:` only `match:`, `replace:`, `delete:` and
  `insert:` (an `add:` there starts a new block and drops the modify); an `add:` block needs a
  `classname`; keys and values are cut at 255 bytes.

A failing file is marked on its line in the pull request, and a comment on the pull request lists
the problems (updated on each push).

## Format

After a pull request is merged, the config files are formatted automatically, so nobody has to:

- `.cfg` files: indented with tabs, one per section level; the values of consecutive `"key" "value"`
  lines line up (padded with spaces; a blank line starts a new group; keys over 32 characters
  keep one space).
- `.hjson` files: indented with two spaces per level.
- All: LF line endings, no trailing spaces, no runs of blank lines.

Only whitespace changes (no line split or joined, no quote added or removed), and a file is
changed only when the servers read it the same before and after. GitHub's web editor and most
others use the same indentation by themselves.
