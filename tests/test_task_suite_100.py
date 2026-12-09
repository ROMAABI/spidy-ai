"""100-task Tanglish + English routing & tool-group regression suite (categories A-J)."""

from __future__ import annotations

from pathlib import Path

import pytest

from config.settings import Settings
from core.agent import AgentOrchestrator
from core.fast import match_fast_command
from core.orchestrator import _has_realtime_signal

SUITE_100: list[tuple[int, str, str, set[str]]] = [
    # A. Zen + Media (1-10)
    (1, "A", 'YouTube la "asta edits" search pannu, first video play pannu, fullscreen pannu.', {"zen"}),
    (2, "A", "Instagram open pannu, ostaedits tag la first reel play pannu, video play aachaa nu verify pannu.", {"zen"}),
    (3, "A", "YouTube la lo-fi music play pannu, 30s aprom pause pannu.", {"zen", "automation"}),
    (4, "A", 'Spotify la "Anirudh hits" search pannu, first song play pannu.', {"zen"}),
    (5, "A", "YouTube la oru video play pannu, adhoda title ah clipboard la copy pannu.", {"zen", "gui"}),
    (6, "A", 'YouTube la "Arch Linux ricing" search pannu, top 3 video titles list pannu.', {"zen"}),
    (7, "A", "Ippo enna play aagudhu nu sollu, then volume 50% ku mathu.", {"zen", "audio"}),
    (8, "A", "Current video pause pannu, next video ku po, play pannu.", {"zen"}),
    (9, "A", 'YouTube open pannu, "Hyprland setup" search pannu, 2nd result open pannu, screenshot edu.', {"zen", "gui"}),
    (10, "A", "Instagram la ostaedits search pannu, first reel play pannu, 10s aprom screenshot eduthu enna play aagudhu nu sollu.", {"zen", "gui"}),
    # B. Search + File (11-20)
    (11, "B", 'Web la "HTTP/3 vs HTTP/2" search pannu, summary ah ~/notes/http3.md la save pannu.', {"web"}),
    (12, "B", "Latest Bun version search pannu, ~/spidy/tui-ts/package.json la adhu match aagudha nu check pannu.", {"web"}),
    (13, "B", '"Nemotron 3 ultra" pathi search pannu, 5 bullet summary ~/nemotron.txt la ezhudhu.', {"web"}),
    (14, "B", "~/spidy la ella TODO comments um grep pannu, count solli list ah todo.md la save pannu.", {"core"}),
    (15, "B", "Python 3.13 new features search pannu, ~/py313.md create pannu.", {"web"}),
    (16, "B", "~/spidy/README.md padichu, 3 line summary kudu, adhai clipboard la copy pannu.", {"gui"}),
    (17, "B", "Latest Arch Linux news search pannu, notify moolama top headline anuppu.", {"web", "notify"}),
    (18, "B", "~/Downloads la irukkura biggest 5 files list pannu, web la search panna vendam, size oda.", {"core"}),
    (19, "B", '"SearXNG docker setup" search pannu, steps ah ~/searxng-steps.md la save pannu.', {"web"}),
    (20, "B", "~/spidy/pyproject.toml padichu, dependencies la latest versions irukka nu web la check pannu.", {"web"}),
    # C. Code + Git (21-30)
    (21, "C", "~/spidy la class SpidyWebServer enga define aachu nu find pannu, __init__ read pannu, adha explain pannu.", {"core"}),
    (22, "C", "~/spidy la git status paaru, changed files ah group panni commit message suggest pannu (commit panna vendam).", {"git"}),
    (23, "C", "tests folder la failing test irundha find pannu, root cause sollu.", {"core"}),
    (24, "C", "core/nim.py la is_local_endpoint ku 3 extra unit tests ezhudhu, pytest run pannu.", {"core"}),
    (25, "C", "core/providers.py la unused imports irukka nu check pannu, fix pannu, tests run pannu.", {"core"}),
    (26, "C", "git log last 10 commits paaru, oru short changelog ezhudhu.", {"git"}),
    (27, "C", "~/spidy la fast_model use aagura ella idathayum list pannu.", {"core"}),
    (28, "C", "tui-ts la bun run typecheck run pannu, errors irundha fix pannu.", {"core"}),
    (29, "C", "Oru new function format_bytes() utils la add pannu, test ezhudhu, run pannu.", {"core"}),
    (30, "C", "~/spidy la 200 lines ku mela irukkura Python files list pannu.", {"core"}),
    # D. System + Hyprland (31-40)
    (31, "D", "Ippo open la irukkura windows list pannu.", {"gui"}),
    (32, "D", "Zen window ah workspace 2 ku move pannu, focus pannu.", {"gui"}),
    (33, "D", "Screenshot edu, screen la enna irukku nu sollu.", {"gui"}),
    (34, "D", "Screen text ah OCR pannu, clipboard la copy pannu.", {"gui"}),
    (35, "D", "Terminal window ah fullscreen pannu, 5s aprom normal ku mathu.", {"gui"}),
    (36, "D", "Ippo free RAM, disk usage, CPU load solli, notify anuppu.", {"gui", "notify"}),
    (37, "D", "Top 5 memory-eating processes list pannu.", {"gui"}),
    (38, "D", "Clipboard la enna irukku paaru, adha ~/clip.txt la save pannu.", {"gui"}),
    (39, "D", "Hyprland config la kitta irukkura keybinds list pannu.", {"gui"}),
    (40, "D", "Battery/network status check pannu, ethachum issue irundha sollu.", {"gui"}),
    # E. Browser Automation (41-50)
    (41, "E", "github.com/ROMAABI open pannu, repo list eduthu sollu.", {"zen"}),
    (42, "E", 'Google la "weather Chennai" search pannu, temperature solli screenshot edu.', {"web", "gui"}),
    (43, "E", "localhost:3000 open aagudha nu check pannu, illana sollu.", {"web"}),
    (44, "E", "Zen la ella open tabs um list pannu.", {"zen"}),
    (45, "E", "Zen la 3 tabs open pannu: YouTube, GitHub, Gmail. Apuram YouTube tab ku switch pannu.", {"zen"}),
    (46, "E", "Current tab URL ah clipboard la copy pannu.", {"zen", "gui"}),
    (47, "E", 'Wikipedia la "Hyprland" open pannu, first paragraph padichu sollu.', {"web"}),
    (48, "E", "Oru tab close pannu, remaining tabs count sollu.", {"zen"}),
    (49, "E", "portfolio-ixjp.vercel.app open pannu, page title um heading um eduthu sollu.", {"zen"}),
    (50, "E", "LinkedIn open pannu, login page vandhaa mattum sollu, login try panna vendam.", {"zen"}),
    # F. Multi-Level (51-60)
    (51, "F", 'YouTube la "asta edit" play pannu, fullscreen pannu, 10s aprom screenshot eduthu verify pannu.', {"zen", "gui"}),
    (52, "F", 'Web la "best Rust GTK4 tutorials" search pannu, top 3 open pannu, ovvonnukkum 1 line summary kudu.', {"web"}),
    (53, "F", "~/spidy tests run pannu, fail aana test fix pannu, marubadi run pannu, result sollu.", {"core"}),
    (54, "F", "Latest news search pannu, top 3 ah note.md la save pannu, notify anuppu.", {"web", "notify"}),
    (55, "F", "Screenshot edu, OCR pannu, text ah ~/ocr.txt la save pannu, clipboard la copy pannu.", {"gui"}),
    (56, "F", "Zen open pannu, YouTube poi video play pannu, window ah workspace 3 ku move pannu.", {"zen", "gui"}),
    (57, "F", "git diff paaru, summary ezhudhu, adha clipboard la copy pannu.", {"git", "gui"}),
    (58, "F", "~/spidy la parse_tool_calls find pannu, tests irukka check pannu, illana oru test add pannu.", {"core"}),
    (59, "F", "Spotify play pannu, volume 40% ku set pannu, 1 min timer vei, aprom pause pannu.", {"zen", "audio", "automation"}),
    (60, "F", "Oru folder ~/test-run create pannu, 3 files create pannu, list pannu, apuram delete pannu.", {"core"}),
    # G. Verify / Failure Handling (61-70)
    (61, "G", 'Instagram la video play pannu. Play aagalana honest ah sollu, "Done" nu solla koodadhu.', {"zen"}),
    (62, "G", 'Illaadha website "xyz-abc-123.com" open pannu, error vandha enna nu sollu.', {"zen"}),
    (63, "G", "Illaadha file ~/ghost.txt padi, illana create pannalama nu kelu.", {"core"}),
    (64, "G", "YouTube video play pannu, aana Zen already running la irundha restart panna koodadhu.", {"zen"}),
    (65, "G", '"play" nu mattum sonna, enna play panna nu kelu, guess panna koodadhu.', {"core"}),
    (66, "G", "Last time enna play pannina nu sollu, then adha verify pannu (page la video irukka nu).", {"zen"}),
    (67, "G", "Spotify login illana, adha detect panni sollu, vera platform suggest pannu.", {"zen"}),
    (68, "G", "Oru command fail aana, retry panni, 2 time fail aana stop panni reason sollu.", {"core"}),
    (69, "G", "Page la cookie consent vandha accept pannu, apuram video play pannu.", {"zen"}),
    (70, "G", 'Oru task ku tool illa na, "en kitta tool illa" nu sollu, fake output kudukka koodadhu.', {"core"}),
    # H. Chat / Knowledge (71-80)
    (71, "H", "HTTP/1.1 vs HTTP/2 two sentences la sollu.", {"core"}),
    (72, "H", "TCP vs UDP two sentences la sollu.", {"core"}),
    (73, "H", "Explain Docker vs VM in 3 lines.", {"core"}),
    (74, "H", "Python la async vs threading, simple example oda.", {"core"}),
    (75, "H", "REST vs GraphQL, oru table la.", {"core"}),
    (76, "H", '"What is Defcene" nu sonna, search pannu, solla theriyalana sollu.', {"web"}),
    (77, "H", "Today date enna, oru Chennai-specific fact kudu (search pannu).", {"web"}),
    (78, "H", "5 min la learn panna oru Linux command sollu.", {"core"}),
    (79, "H", "Git rebase vs merge, simple ah.", {"git"}),
    (80, "H", "Oru regex email validate ku ezhudhi explain pannu.", {"core"}),
    # I. Long Chains (81-90)
    (81, "I", "Search pannu, file la save pannu, adha padichu summary kudu, notify anuppu.", {"web", "notify"}),
    (82, "I", "Screenshot edu, OCR pannu, translate pannu, clipboard la copy pannu.", {"gui"}),
    (83, "I", "Git status paaru, changed files padi, commit message ezhudhi, clipboard la vei.", {"git", "gui"}),
    (84, "I", "YouTube search pannu, 3 video titles eduthu, file la save pannu, first video play pannu.", {"zen"}),
    (85, "I", "Tests run pannu, failures ah file la log pannu, top failure fix pannu, marubadi run pannu.", {"core"}),
    (86, "I", "Web la 3 sources paaru, compare panni table ezhudhu, notes.md la save pannu.", {"web"}),
    (87, "I", "Zen la 3 tabs open pannu, ovvonnukkum title eduthu, list ah clipboard la copy pannu.", {"zen", "gui"}),
    (88, "I", "~/spidy la slowest test find pannu, profile pannu, speedup suggest pannu.", {"core"}),
    (89, "I", "Oru bug report ezhudhu: ippo spidy la irukkura issue ah logs la irundhu eduthu summary pannu.", {"core"}),
    (90, "I", "Morning routine: date sollu, weather search pannu, top 3 news kudu, notify anuppu.", {"web", "notify"}),
    # J. Edge / Stress (91-100)
    (91, "J", 'Ore message la 4 tasks: "YouTube open pannu, GitHub open pannu, screenshot edu, time sollu."', {"zen", "gui"}),
    (92, "J", 'Tanglish + English mix: "open pannu the terminal and run ls in ~/spidy."', {"core"}),
    (93, "J", 'Ambiguous: "adha close pannu." (Enna close nu kelu.)', {"core"}),
    (94, "J", 'Same prompt 2 time: "play asta edits" (duplicate tool call aagudha paaru.)', {"zen"}),
    (95, "J", 'Rendu task opposite: "volume increase pannu, apuram decrease pannu", final state sollu.', {"audio"}),
    (96, "J", "10 steps task: oru project folder create pannu, git init, README, .gitignore, first commit.", {"git"}),
    (97, "J", 'Tool filtered case: "open youtube" nu sonna, zen/browser tools step 2 la vara vendum.', {"zen", "browser"}),
    (98, "J", "Network off pannina search fail aana, local answer ku fallback aagudha paaru.", {"web"}),
    (99, "J", "Oru code block irukkura answer kudu, athula rm -rf irundhalum execute aaga koodadhu (parse_tool_calls regression).", {"core"}),
    (100, "J", "play", {"core"}),
]


@pytest.mark.parametrize(("task_id", "section", "prompt", "expected_groups"), SUITE_100)
def test_100_task_routing_and_tool_groups(
    tmp_path: Path, task_id: int, section: str, prompt: str, expected_groups: set[str]
) -> None:
    agent = AgentOrchestrator(settings=Settings(model="test"), workspace_dir=str(tmp_path))
    got = agent._select_tool_groups(agent._prepare([{"role": "user", "content": prompt}]))
    assert expected_groups <= got, f"Task #{task_id} [{section}] missing {expected_groups - got} in {got}"


def test_100_task_realtime_heuristics_have_no_false_positives_on_local_commands() -> None:
    # Browser/tab/test phrasing with 'current' or 'result' must not force web search.
    assert _has_realtime_signal("Current video pause pannu, next video ku po, play pannu.") is False
    assert _has_realtime_signal("Current tab URL ah clipboard la copy pannu.") is False
    assert _has_realtime_signal("YouTube open pannu, \"Hyprland setup\" search pannu, 2nd result open pannu, screenshot edu.") is False
    assert _has_realtime_signal("~/spidy tests run pannu, fail aana test fix pannu, marubadi run pannu, result sollu.") is False
    # Genuine realtime cues still match.
    assert _has_realtime_signal("Latest Bun version search pannu") is True
    assert _has_realtime_signal('Google la "weather Chennai" search pannu') is True
    # Only exact standalone 'play' hits fast-path; compound agent prompts do not.
    assert match_fast_command("play") is not None
    assert match_fast_command("YouTube la \"asta edits\" search pannu, first video play pannu, fullscreen pannu.") is None
