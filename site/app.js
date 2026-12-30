"use strict";

const $ = id => document.getElementById(id);

const state = {
    manifest: null,
    report: null,
    comparison: null,
    history: [],
    rankingMode: "adjusted",
    sortKey: "display_rank",
    sortDirection: 1,
    selectedPlayer: null,
    requestId: 0
};

const number = (value, digits = 0) =>
    value == null
        ? "-"
        : Number(value).toLocaleString("en-US", {
            minimumFractionDigits: digits,
            maximumFractionDigits: digits
        });

const signed = (value, digits = 2) =>
    value == null
        ? "-"
        : `${value > 0 ? "+" : ""}${number(value, digits)}`;

const escapeHTML = value =>
    String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[char]);

function changeClass(value) {
    if (value > 0) return "positive";
    if (value < 0) return "negative";
    return "";
}

async function loadJSON(path) {
    const response = await fetch(path, {
        cache: "no-cache"
    });

    if (!response.ok) {
        throw new Error(
            `Unable to load ${path}: HTTP ${response.status}`
        );
    }

    return response.json();
}

function card(label, value, note = "") {
    return `
        <article class="stat-card">
            <div class="stat-label">
                ${escapeHTML(label)}
            </div>
            <div class="stat-value">
                ${escapeHTML(value)}
            </div>
            <div class="stat-note">
                ${escapeHTML(note)}
            </div>
        </article>
    `;
}

function showError(error) {
    $("error-message").hidden = false;
    $("error-message").textContent = error.message;
    console.error(error);
}

function renderSummary() {
    const r = state.report;
    $("minimum-rounds-note").textContent = `Minimum ${r.minimum_matches} matches required for leaderboard ranking.`;
    const s = r.summary;
    const leader = r.players.find(p => p.rank === 1);

    const participation = r.roster_members
        ? r.active_players / r.roster_members * 100
        : 0;

    $("report-period").textContent =
        `${r.period_start} through ${r.period_end} | Eastern Time`;

    $("summary-cards").innerHTML = [
        card("Player Matches", number(s.player_rounds)),
        card(
            "Active members",
            `${r.active_players} / ${r.roster_members}`,
            `${number(participation, 2)}% participation`
        ),
        card(
            "Clan level",
            state.manifest.collection.clan_level ?? "Unavailable",
            "Current official PUBG clan level"
        ),
        card(
            "Qualified players",
            r.eligible_players,
            `${r.minimum_matches}-round minimum`
        ),
        card(
            "Individual Raw KAD Leader",
            leader ? leader.name : "None",
            leader ? `${number(leader.kad, 2)} KAD` : ""
        ),
        card("Total kills", number(s.kills)),
        card("Total assists", number(s.assists)),
        card("Clan Average Damage per Match", number(s.adr, 2)),
        card("Clan Raw KAD", number(s.kad, 2)),
        card("Player Wins", number(s.player_wins)),
        card("Win Rate", `${number(s.win_pct, 2)}%`)
    ].join("");
}

function percent(value, digits = 2) {
    return value == null ? "-" : `${number(value, digits)}%`;
}

function adjustedAvailable() {
    return state.report?.players.some(
        p => p.adjusted_rank != null
    ) ?? false;
}


function renderAwards() {
    const summary = state.report.adjusted_rankings;
    const selector = $("ranking-mode");
    const available = adjustedAvailable();

    selector.options[0].disabled = !available;

    if (!available) {
        state.rankingMode = "raw";
    }

    selector.value = state.rankingMode;

    const raw = state.report.raw_rankings;
    const rawMvp = raw?.highest_raw_kad;
    const rawLast = raw?.extinguisher;
    const mvp = summary?.highest_adjusted_kad;
    const last = summary?.extinguisher;

    $("fire-awards").innerHTML = [
        card(
            "Raw MVP",
            rawMvp?.name ?? "Unavailable",
            rawMvp ? `${number(rawMvp.raw_kad, 3)} raw KAD`
                : "No qualifying award available"
        ),
        card(
            "Raw Fire Extinguisher",
            rawLast?.name ?? "Unavailable",
            rawLast ? `${number(rawLast.raw_kad, 3)} raw KAD`
                : "At least two qualifying players required"
        ),
        card(
            "Adjusted MVP",
            mvp?.name ?? "Unavailable",
            mvp
                ? `${number(mvp.adjusted_kad, 3)} adjusted KAD`
                : "Complete reference coverage required"
        ),
        card(
            "Adjusted Fire Extinguisher",
            last?.name ?? "Unavailable",
            last
                ? `${number(last.adjusted_kad, 3)} adjusted KAD`
                : "Complete reference coverage required"
        )
    ].join("");

    const notes = [];

    if (summary?.status === "provisional") {
        notes.push("PROVISIONAL AWARDS");
    } else if (summary?.status === "incomplete_reference") {
        notes.push("Incomplete reference coverage. Adjusted awards withheld.");
    } else if (!summary || summary.status === "missing_reference") {
        notes.push("No reference snapshot available for this week.");
    }

    if (summary?.reference_observed_at) {
        notes.push(
            "Latest archived reference observation: " +
            new Date(summary.reference_observed_at)
                .toLocaleString("en-US", {
                    timeZone: "America/New_York",
                    timeZoneName: "short"
                })
        );
    }

    if (summary?.reference_source) {
        notes.push(
            "Reference source: " + summary.reference_source
        );
    }

    notes.push(...(summary?.warnings || []));

    $("award-note").textContent = notes.join(" | ");
}

function renderLeaderboard() {
    if (!state.report) return;

    const adjusted =
        state.rankingMode === "adjusted" && adjustedAvailable();

    $("leaderboard").dataset.rankingMode =
        adjusted ? "adjusted" : "raw";

    const search = $("player-search").value
        .trim().toLowerCase();

    const filter = $("qualification-filter").value;

    const changes = new Map(
        (state.comparison?.players || [])
            .map(p => [p.account_id, p])
    );

    let players = state.report.players.map(p => ({
        ...p,
        display_rank: adjusted
            ? p.adjusted_rank ?? null
            : p.rank,
        display_eligible: adjusted
            ? p.adjusted_rank != null
            : p.eligible,
        rank_change:
            changes.get(p.account_id)?.rank_change ?? null,
        kad_change:
            changes.get(p.account_id)?.kad_change ?? null,
        eligibility_status:
            changes.get(p.account_id)?.eligibility_status
    }));

    players = players.filter(p => {
        if (!p.name.toLowerCase().includes(search)) {
            return false;
        }

        if (filter === "qualified" && !p.display_eligible) {
            return false;
        }

        if (filter === "unqualified" && p.display_eligible) {
            return false;
        }

        return true;
    });

    players.sort((a, b) => {
        const x = a[state.sortKey];
        const y = b[state.sortKey];

        if (x == null && y == null) return 0;
        if (x == null) return 1;
        if (y == null) return -1;

        const result = typeof x === "string"
            ? x.localeCompare(y)
            : x - y;

        return result * state.sortDirection;
    });

    $("leaderboard-body").innerHTML = players.map(p => {
        const awards = state.rankingMode === "adjusted"
            ? state.report.adjusted_rankings
            : state.report.raw_rankings;

        const mvp = state.rankingMode === "adjusted"
            ? awards?.highest_adjusted_kad
            : awards?.highest_raw_kad;

        const classes = [
            mvp?.account_id === p.account_id
                ? "mvp-row" : "",
            awards?.extinguisher?.account_id === p.account_id
                ? "extinguisher-row" : "",
            p.display_eligible ? "" : "unqualified",
            p.name.toLowerCase() === "bmorebullets"
                ? "highlight" : ""
        ].join(" ");

        let movement = signed(p.rank_change, 0);

        if (p.eligibility_status === "newly_qualified") {
            movement = "NEW";
        }

        if (p.eligibility_status === "no_longer_qualified") {
            movement = "OUT";
        }

        return `
            <tr class="${classes}">

                <td>${p.rank ?? "-"}</td>
                <td>${p.adjusted_rank ?? "-"}</td>
                <td>
                    <button class="player-link"
                        data-player="${escapeHTML(p.account_id)}">
                        ${escapeHTML(p.name)}
                    </button>
                </td>
                <td>${number(p.rounds)}</td>
                <td>${number(p.wins)}</td>
                <td>${number(p.win_pct, 2)}%</td>
                <td>${number(p.kills)}</td>
                <td>${number(p.assists)}</td>
                <td>${number(p.adr, 2)}</td>
                <td class="kad">${number(p.kad, 2)}</td>
                <td class="kad">${number(p.adjusted_kad, 3)}</td>
                <td>${percent(p.official_weekly_bot_pct)}</td>
                <td class="${changeClass(p.rank_change)}">
                    ${movement}
                </td>
                <td class="${changeClass(p.kad_change)}">
                    ${signed(p.kad_change)}
                </td>
            </tr>
        `;
    }).join("");

    if (!players.length) {
        $("leaderboard-body").innerHTML =
            '<tr><td colspan="14">No matching players.</td></tr>';
    }

    document.querySelectorAll("[data-player]")
        .forEach(button => {
            button.addEventListener("click", () => {
                state.selectedPlayer = button.dataset.player;
                $("player-select").value = state.selectedPlayer;
                renderPlayer();

                $("player-select").scrollIntoView({
                    behavior: "smooth",
                    block: "center"
                });
            });
        });
}

function renderPlayerSelector() {
    const players = [...state.report.players].sort(
        (a, b) => a.name.localeCompare(b.name)
    );

    $("player-select").innerHTML = players.map(p =>
        `<option value="${escapeHTML(p.account_id)}">
            ${escapeHTML(p.name)}
        </option>`
    ).join("");

    if (!players.some(
        p => p.account_id === state.selectedPlayer
    )) {
        const preferred = players.find(
            p => p.name.toLowerCase() === "bmorebullets"
        );

        state.selectedPlayer =
            preferred?.account_id ??
            players[0]?.account_id ??
            null;
    }

    $("player-select").value = state.selectedPlayer ?? "";
}

function renderPlayer() {
    const p = state.report.players.find(
        player => player.account_id === state.selectedPlayer
    );

    if (!p) {
        $("player-details").innerHTML = "";
        $("player-history").innerHTML = "";
        return;
    }

    $("player-details").innerHTML = [
        card("Player", p.name),
        card("Raw rank", p.rank ?? "Unqualified"),
        card("Adjusted rank", p.adjusted_rank ?? "Unavailable"),
        card("Adjusted KAD", number(p.adjusted_kad, 3)),
        card("Official Weekly Bot Percentage", percent(p.official_weekly_bot_pct)),
        card("Matches", number(p.rounds)),
        card("KAD", number(p.kad, 2)),
        card("Average Damage per Match", number(p.adr, 2)),
        card("Kills", number(p.kills)),
        card("Assists", number(p.assists)),
        card("Damage", number(p.damage, 2)),
        card("Wins", number(p.wins)),
        card("Win Rate", `${number(p.win_pct, 2)}%`),
        card("Top 10 Finishes", number(p.top10)),
        card("Kills per Match", number(p.kpr, 2)),
        card("Assists per Match", number(p.apr, 2)),
        card("Knocks", number(p.knocks)),
        card("Revives", number(p.revives)),
        card("Headshots", number(p.headshots)),
        card(
            "Headshot rate",
            `${number(p.headshot_pct, 2)}%`
        ),
        card(
            "Longest kill",
            `${number(p.longest_kill_m, 2)} m`
        ),
        card(
            "Average survival",
            `${number(p.avg_survival_min, 2)} min`
        )
    ].join("");

    renderHistory();
    renderChemistry();
}

function renderHistory() {
    const history = state.history.map(report => ({
        date: report.period_start,
        player: report.players.find(
            p => p.account_id === state.selectedPlayer
        )
    })).filter(item =>
        item.player && item.player.rounds > 0
    ).sort((a, b) => a.date.localeCompare(b.date));

    if (!history.length) {
        $("player-history").innerHTML =
            "<p>No recorded performance history.</p>";
        return;
    }

    const maximum = Math.max(
        1, ...history.map(item => item.player.kad)
    );

    $("player-history").innerHTML =
        "<h3>Historical KAD</h3>" +
        history.map(item => `
            <div class="history-row">
                <span>${escapeHTML(item.date)}</span>
                <div class="history-track">
                    <div class="history-bar"
                        style="width:${Math.max(
                            0, item.player.kad / maximum * 100
                        )}%">
                    </div>
                </div>
                <strong>${number(item.player.kad, 2)}</strong>
            </div>
        `).join("") +
        '<p class="section-note">' +
        'Historical coverage may be incomplete. ' +
        'See data quality warnings.</p>';
}

function renderComparison() {
    if (!state.comparison) {
        $("comparison-summary").innerHTML =
            "<p>No previous-week comparison available.</p>";
        return;
    }

    const c = state.comparison;
    const s = c.summary;

    $("comparison-summary").innerHTML = [
        card(
            "Comparison status",
            c.comparison_status === "provisional"
                ? "Provisional"
                : "No known warnings"
        ),
        card(
            "Rounds change",
            signed(s.player_rounds.change, 0),
            s.player_rounds.pct_change == null
                ? "No percentage baseline"
                : `${signed(s.player_rounds.pct_change)}%`
        ),
        card("KAD change", signed(s.kad.change)),
        card("Average Damage per Match Change", signed(s.adr.change)),
        card("Kills change", signed(s.kills.change, 0)),
        card("Assists change", signed(s.assists.change, 0)),
        card(
            "Win rate change",
            `${signed(s.win_pct.change)} pp`
        ),
        card(
            "Active players change",
            signed(s.active_players.change, 0)
        ),
        card(
            "Qualified players change",
            signed(s.eligible_players.change, 0)
        )
    ].join("");
}

function renderWarnings() {
    const warnings = new Set([
        ...(state.report.adjusted_rankings?.warnings || []),
        ...(state.report.roster_warnings || []),
        ...(state.comparison?.warnings || []),
        ...(state.manifest.collection?.warnings || [])
    ]);

    if (state.report.period_start <= "2026-12-07") {
        warnings.add(
            "This reporting period has potentially incomplete " +
            "historical match coverage."
        );
    }

    warnings.add(
        "Reports use the roster verified when they were generated. " +
        "Membership at the time of each historical match " +
        "has not been independently established."
    );

    if (state.manifest.collection?.discovery_member_count == null) {
        warnings.add(
            "Automatic discovery of new clan members is disabled."
        );
    }

    $("data-warnings").innerHTML =
        [...warnings].map(warning =>
            `<div class="warning">${escapeHTML(warning)}</div>`
        ).join("");
}

function configureDownloads(entry) {
    const links = {
        "weekly-csv": entry.weekly_csv,
        "weekly-json": entry.weekly_json,
        "comparison-csv": entry.comparison_csv,
        "comparison-json": entry.comparison_json
    };

    for (const [id, path] of Object.entries(links)) {
        const link = $(id);

        link.hidden = !path;

        if (path) {
            link.href = path;
        } else {
            link.removeAttribute("href");
        }
    }
}

async function selectWeek(date) {
    const entry = state.manifest.weeks.find(
        week => week.start === date
    );

    if (!entry) return;

    const requestId = ++state.requestId;

    $("error-message").hidden = true;

    const [report, comparison] = await Promise.all([
        loadJSON(entry.weekly_json),
        entry.comparison_json
            ? loadJSON(entry.comparison_json)
            : Promise.resolve(null)
    ]);

    if (requestId !== state.requestId) return;

    state.report = report;
    state.comparison = comparison;

    state.rankingMode = adjustedAvailable() ? "adjusted" : "raw";
    state.sortKey = "display_rank";
    state.sortDirection = 1;

    renderSummary();
    renderAwards();
    renderLeaderboard();
    renderPlayerSelector();
    renderPlayer();
    renderComparison();
    renderChemistry();
    renderWarnings();
    configureDownloads(entry);
}

async function initialize() {
    state.manifest = await loadJSON("data/manifest.json");

    if (!state.manifest.weeks.length) {
        throw new Error("No weekly reports are available.");
    }

    const collection = state.manifest.collection;

    $("collection-status").textContent = collection?.checked_at
        ? "Roster checked: " + new Date(
            collection.checked_at
        ).toLocaleString("en-US", {
            timeZone: "America/New_York",
            timeZoneName: "short"
        })
        : "Roster check timestamp unavailable";

    $("week-select").innerHTML =
        state.manifest.weeks.map(week =>
            `<option value="${escapeHTML(week.start)}">
                ${escapeHTML(week.start)} to
                ${escapeHTML(week.end)}
            </option>`
        ).join("");

    $("week-select").addEventListener("change", event => {
        selectWeek(event.target.value).catch(showError);
    });

    $("ranking-mode").addEventListener("change", event => {
        state.rankingMode = event.target.value;
        state.sortKey = "display_rank";
        state.sortDirection = 1;
        renderLeaderboard();
    });

    $("player-search").addEventListener(
        "input", renderLeaderboard
    );

    $("qualification-filter").addEventListener(
        "change", renderLeaderboard
    );

    $("player-select").addEventListener("change", event => {
        state.selectedPlayer = event.target.value;
        renderPlayer();
    });

    document.querySelectorAll("th[data-sort]")
        .forEach(header => {
            const sort = () => {
                const key = header.dataset.sort;

                if (state.sortKey === key) {
                    state.sortDirection *= -1;
                } else {
                    state.sortKey = key;
                    state.sortDirection =
                        ["rank", "display_rank", "adjusted_rank", "name"].includes(key)
                            ? 1 : -1;
                }

                document.querySelectorAll("th[data-sort]")
                    .forEach(th => th.removeAttribute("aria-sort"));

                header.setAttribute(
                    "aria-sort",
                    state.sortDirection === 1
                        ? "ascending" : "descending"
                );

                renderLeaderboard();
            };

            header.tabIndex = 0;
            header.addEventListener("click", sort);

            header.addEventListener("keydown", event => {
                if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    sort();
                }
            });
        });

    $('chemistry-size').addEventListener('change', renderChemistry);
    $('chemistry-player').addEventListener('change', event => {
        state.selectedPlayer = event.target.value;
        $('player-select').value = state.selectedPlayer;
        renderPlayer();
    });

    await selectWeek(state.manifest.weeks[0].start);

    const results = await Promise.allSettled(
        state.manifest.weeks.map(
            week => loadJSON(week.weekly_json)
        )
    );

    state.history = results
        .filter(result => result.status === "fulfilled")
        .map(result => result.value);

    renderHistory();

    if (results.some(result => result.status === "rejected")) {
        const warning = document.createElement("p");
        warning.className = "warning";
        warning.textContent =
            "Some historical reports could not be loaded.";
        $("player-history").appendChild(warning);
    }
}


function chemistryTable(headers, rows) {
    if (!rows.length) return '<p>No records available.</p>';
    return '<table class="chemistry-table"><thead><tr>' + headers.map(h => `<th scope="col">${escapeHTML(h)}</th>`).join('') + '</tr></thead><tbody>' + rows.map(r => '<tr>' + r.map(v => `<td>${escapeHTML(v)}</td>`).join('') + '</tr>').join('') + '</tbody></table>';
}
function chemistryMetrics(r) {
    return [number(r.rounds), number(r.player_rounds), number(r.wins), number(r.unresolved), percent(r.win_rate), number(r.kills), number(r.assists), number(r.damage, 1), number(r.kad, 3), percent(r.official_bot_exposure_pct)];
}
const chemistryHeaders = ['Shared Rounds','Player Matches','Wins','Unresolved Matches','Win Rate','Kills','Assists','Damage','KAD','Official Bot Percentage'];
function renderChemistry() {
    const c = state.report?.team_chemistry;
    const available = c && Array.isArray(c.composition) && c.rankings && Array.isArray(c.comparisons) && Array.isArray(c.comparison_coverage);
    $('chemistry-note').textContent = available ? `Status: ${c.status ?? 'Unknown'} | Membership basis: ${c.membership_basis ?? 'Unknown'} | Placement discrepancies: ${number(c.placement_discrepancies)} | Win-status conflicts: ${number(c.win_status_conflicts)} | Combination rankings may overlap across team sizes.` : 'Team chemistry unavailable for this reporting week.';
    for (const id of ['chemistry-size','chemistry-player']) $(id).disabled = !available;
    if (!available) {
        for (const id of ['chemistry-summary','chemistry-composition','chemistry-rankings','chemistry-comparisons','chemistry-player','chemistry-ranking-note']) $(id).textContent = '';
        return;
    }
    $('chemistry-summary').innerHTML = [card('Unique matches',number(c.unique_matches)),card('Confirmed unique clan wins',number(c.confirmed_unique_clan_wins)),card('Verified clan teams',number(c.verified_clan_teams)),card('Unresolved matches',number(c.unresolved_matches))].join('');
    $('chemistry-composition').innerHTML = chemistryTable(['Clan members',...chemistryHeaders],c.composition.map(r=>[r.clan_members,...chemistryMetrics(r)]));
    const group=c.rankings[$('chemistry-size').value];
    const combinations=group?.combinations ?? [];
    const eligible=combinations.filter(r=>r.eligible && r.rounds>=2);
    const mostActive=eligible.filter(r=>Number.isInteger(r.activity_rank)).sort((a,b)=>a.activity_rank-b.activity_rank).slice(0,3);
    const highestWinRate=eligible.filter(r=>Number.isInteger(r.win_rate_rank)).sort((a,b)=>a.win_rate_rank-b.win_rate_rank).slice(0,3);
    const headers=['Rank','Members','Shared Rounds','Wins','Win Rate','KAD'];
    const rankedTable=(rows,key)=>chemistryTable(headers,rows.map(r=>[r[key],r.members.map(m=>m.name).join(' + '),number(r.rounds),number(r.wins),r.win_rate==null?'Unavailable':percent(r.win_rate),number(r.kad,3)]));
    $('chemistry-ranking-note').textContent=group?`Minimum ${group.minimum_rounds} shared rounds | ${group.eligible_count} eligible combinations | Top 3 per ranking`:'No combination data.';
    $('chemistry-rankings').innerHTML='<h4>Most Active Teams</h4><p class="section-note">Most shared rounds; win rate breaks ties.</p>'+rankedTable(mostActive,'activity_rank')+'<h4>Highest Win Rate</h4><p class="section-note">Highest win rate; shared rounds break ties. Teams with unavailable win rates are not ranked here.</p>'+rankedTable(highestWinRate,'win_rate_rank');
    const selector=$('chemistry-player');
    const players=[...c.comparison_coverage].sort((a,b)=>a.name.localeCompare(b.name));
    const selected=state.selectedPlayer;
    selector.innerHTML=players.map(p=>`<option value="${escapeHTML(p.account_id)}">${escapeHTML(p.name)}</option>`).join('');
    selector.value=players.some(p=>p.account_id===selected)?selected:(players[0]?.account_id??'');
    const comparisons=c.comparisons.filter(r=>r.account_id===selector.value).sort((a,b)=>b.with.rounds-a.with.rounds);
    $('chemistry-comparisons').innerHTML=chemistryTable(['Teammate','Matches With','Matches Without','KAD With','KAD Without','KAD Difference','Win Rate With','Win Rate Without','Win Rate Difference (Percentage Points)'],comparisons.map(r=>[r.partner_name,number(r.with.rounds),number(r.without.rounds),number(r.with.kad,3),number(r.without.kad,3),signed(r.kad_delta,3),percent(r.with.win_rate),percent(r.without.win_rate),signed(r.win_rate_delta_pp)]));
}

initialize().catch(showError);
