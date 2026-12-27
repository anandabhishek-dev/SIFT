"use client";
import { useState, useRef, useEffect } from "react";
import {
  Activity,
  ArrowUpRight,
  ArrowRight,
  BookOpen,
  ChartNoAxesColumn,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleAlert,
  Clock3,
  Code2,
  Copy,
  Database,
  FileSearch,
  FileText,
  Globe,
  Layers,
  Link2,
  ListTree,
  LoaderCircle,
  RefreshCw,
  Search,
  ShieldCheck,
  Table2,
  Terminal,
  X,
  FlaskConical,
  BadgeDollarSign,
  Braces,
  Cloud,
  ScanText,
} from "lucide-react";

const api = process.env.NEXT_PUBLIC_API_URL || "";
const roles = [
  ["engineering", "Engineering", Code2],
  ["security", "Security", ShieldCheck],
  ["sales", "Sales", BadgeDollarSign],
];
const times = {
  any: "Any time",
  day: "Past day",
  week: "Past week",
  month: "Past month",
  year: "Past year",
};
const tiers = {
  L1: "L1 · Redis",
  L2: "L2 · SQLite",
  L3: "L3 · Internet",
  Sample: "Local sample",
};
const steps = [
  ["Find sources", Search],
  ["Inspect page", ListTree],
  ["Open slice", ScanText],
];
const nice = (s) => s.replaceAll("_", " ");
const duration = (n) =>
  n < 1000 ? n.toFixed(n < 10 ? 2 : 0) + " ms" : (n / 1000).toFixed(2) + " s";
const displayDate = (s) =>
  s
    ? new Date(s + "T00:00:00").toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
        year: "numeric",
      })
    : "Unknown date";
const problems = {
  providers_unavailable:
    "Search providers are unavailable. Check your connection or Tavily key, or switch to Sample data.",
  slice_missing_or_changed:
    "This page changed. Run Inspect again for new slice IDs.",
  non_public_host: "Choose a public web address.",
  js_required:
    "This page requires JavaScript. Only configured hosts can use the renderer.",
  timeout: "This page timed out. Try a different source.",
};
async function post(path, payload) {
  const r = await fetch(api + "/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  let data;
  try {
    data = await r.json();
  } catch {
    throw Error("The API did not return JSON. Check the local server.");
  }
  if (!r.ok) {
    const k = data.detail;
    throw Error(
      typeof k == "string"
        ? problems[k] || nice(k)
        : "Check the URL and search fields.",
    );
  }
  return { ...data, wireTokens: Number(r.headers.get("X-Sift-Tokens")) };
}
function Tags({ items }) {
  return items?.length ? (
    <div className="tags">
      {items.map((s) => (
        <span className="tag" key={s}>
          <CircleAlert size={13} />
          {nice(s)}
        </span>
      ))}
    </div>
  ) : null;
}

function Dialog({ title, close, children }) {
  const ref = useRef(null);
  useEffect(() => {
    let el = ref.current;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="dialogbody">
        <div className="row">
          <h2>{title}</h2>
          <button className="icon" aria-label="Close" onClick={close}>
            <X size={19} />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
function Clip({ text }) {
  const [done, set] = useState(false);
  return (
    <button
      className="minor"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          set(true);
          setTimeout(() => set(false), 1300);
        } catch {
          window.prompt("Copy", text);
        }
      }}
    >
      {done ? <Check /> : <Copy />}
      {done ? "Copied" : "Copy"}
    </button>
  );
}
function Trace({ history, move, show, busy }) {
  const current = history[history.length - 1];
  return (
    <aside>
      <section className="panel trace">
        <div className="row">
          <h3>
            <Activity />
            Execution trace
          </h3>
          {!!current && (
            <span className="timer">
              {duration(
                history.reduce((n, h) => n + (h?.trace.elapsed_ms || 0), 0),
              )}
            </span>
          )}
        </div>
        <div className="timeline">
          {steps.map(([name, Icon], i) => {
            const item = history[i],
              active = i === history.length - 1,
              loading = busy === i,
              trace = item?.trace;
            return (
              <div
                className={
                  "event " + (item ? "ok " : "") + (active ? "active" : "")
                }
                key={name}
              >
                <div className="node">
                  {loading ? (
                    <LoaderCircle className="spin" />
                  ) : item ? (
                    <Check />
                  ) : (
                    <Icon />
                  )}
                </div>
                <div className="grow">
                  <button
                    className="line"
                    disabled={!item || busy != null}
                    onClick={() => move(i)}
                  >
                    {name}
                    {trace && <small>{duration(trace.elapsed_ms)}</small>}
                  </button>
                  {loading ? (
                    <p>Running…</p>
                  ) : item ? (
                    <>
                      <div className="tier">
                        <Database />
                        {tiers[trace.tier]}
                      </div>
                      {i === 0 && (
                        <p>
                          {item.candidates} candidates · {item.usable}{" "}
                          accessible
                        </p>
                      )}
                      {i === 1 && <p>{item.outline.length} slices shown</p>}
                      {i === 2 && <p>{item.slice_tokens} text tokens</p>}
                      {trace.steps.length > 1 && (
                        <div className="timings">
                          {trace.steps.map((x) => (
                            <div key={x.label}>
                              {x.label}
                              <small>{duration(x.ms)}</small>
                            </div>
                          ))}
                        </div>
                      )}
                    </>
                  ) : (
                    <p>
                      {i === 0
                        ? "Direct URL"
                        : i === 1
                          ? "Select a search result"
                          : "Choose a section"}
                    </p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
        {current && (
          <button className="wide" onClick={show}>
            <Braces />
            View response JSON
            <ChevronRight />
          </button>
        )}
      </section>
      {history[0] && (
        <section className="notes">
          <div>
            <Layers />
            Ranker<b>{history[0].ranker}</b>
          </div>
          <div>
            <Globe />
            Provider<b>{history[0].provider_used || "None"}</b>
          </div>
          {Object.entries(history[0].filtered).map(([k, n]) => (
            <div key={k}>
              <CircleAlert />
              {nice(k)}
              <b>{n} filtered</b>
            </div>
          ))}
          {history[0].failed_queries > 0 && (
            <p>{history[0].failed_queries} provider queries failed</p>
          )}
        </section>
      )}
    </aside>
  );
}
function Results({ response, onSelect, busy }) {
  const icons = [Cloud, Terminal, Activity];
  if (!response.results.length)
    return (
      <div className="panel empty">
        <FileSearch />
        <h3>No matching pages</h3>
        <p>
          Try a broader date range or a different question.{" "}
          {response.mode === "sample"
            ? "Sample data only covers Northwind Cloud."
            : "Blocked pages are excluded."}
        </p>
      </div>
    );
  return (
    <div className="cards">
      {response.results.map((r, i) => {
        const Icon = icons[i % icons.length];
        return (
          <article className="panel result" key={r.url}>
            <button
              className="pick"
              title={"Inspect " + r.url}
              onClick={() => onSelect(r.url)}
              disabled={busy != null}
            >
              <span className={"avatar a" + (i % icons.length)}>
                <Icon />
              </span>
              <span className="grow">
                <span className="domain">
                  {new URL(r.url).hostname}
                  <span className="sep">/</span>
                  <span className="path">
                    {new URL(r.url).pathname.slice(1)}
                  </span>
                </span>
                <span className="title">{r.title}</span>
                <span className="details">
                  <span
                    className="score"
                    title="Heuristic score from code, citations, measurements, dates and duplication. Not a probability."
                  >
                    <ShieldCheck />
                    {r.trust_score == null
                      ? "Trust unknown"
                      : Math.round(100 * r.trust_score) + "% trust"}
                  </span>
                  <span>{displayDate(r.published_or_updated_date)}</span>
                  <span className={"status " + r.freshness_status}>
                    {r.freshness_status}
                  </span>
                </span>
                <span className="reason">{r.reason}</span>
              </span>
              <span className="arr">
                <ChevronRight />
              </span>
            </button>
            {!!r.warnings.length && <Tags items={r.warnings} />}
          </article>
        );
      })}
    </div>
  );
}
function Outline({ page, open, busy, question, setQuestion, inspect }) {
  return (
    <section className="panel reader">
      <div className="row">
        <h3>
          <ListTree />
          Page outline
        </h3>
        <small>{page.full_tokens.toLocaleString()} text tokens</small>
      </div>
      <div className="source">{page.source_url}</div>
      <form
        className="ask"
        onSubmit={(e) => {
          e.preventDefault();
          inspect(page.url, question);
        }}
      >
        <input
          aria-label="Question about this page"
          placeholder="Ask a question about this source"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          required
          maxLength={400}
        />
        <button disabled={busy != null} className="minor">
          Inspect
          <ArrowRight />
        </button>
      </form>
      <Tags
        items={
          page.changed ? [...page.warnings, "content_changed"] : page.warnings
        }
      />
      {page.status !== "ok" && (
        <p>{problems[page.status] || nice(page.status)}</p>
      )}
      {page.outline.map((s) => {
        const I =
          s.kind === "table"
            ? Table2
            : s.kind === "chart"
              ? ChartNoAxesColumn
              : FileText;
        return (
          <button
            disabled={busy != null}
            key={s.slice_id}
            className={
              "slice " +
              (s.slice_id === page.recommended_slice_id ? "best" : "")
            }
            onClick={() => open(s.slice_id)}
          >
            <I />
            <span className="grow">
              {s.heading}
              {s.slice_id === page.recommended_slice_id && <em>Best match</em>}
            </span>
            <small>{s.estimated_tokens} tok</small>
            <ChevronRight />
          </button>
        );
      })}
    </section>
  );
}
function Evidence({ item, verify, busy, history }) {
  const [claim, setClaim] = useState(item.lastClaim || "");
  const wire = history.reduce((n, h) => n + (h?.wireTokens || 0), 0);
  const saved = 100 * (1 - wire / Math.max(1, item.full_tokens));
  const cells = (row, i, Tag) => (
    <tr key={i}>
      {row.map((v, j) => (
        <Tag key={j}>{v}</Tag>
      ))}
    </tr>
  );
  return (
    <section className="panel reader">
      <div className="row">
        <h3>{item.heading}</h3>
        <Clip text={item.text} />
      </div>
      <div className="source">
        {item.source_url.includes(".invalid/") ? (
          item.source_url
        ) : (
          <a href={item.source_url} target="_blank" rel="noreferrer">
            {item.source_url} ↗
          </a>
        )}
      </div>
      <div className="extract">
        {item.kind === "table" ? (
          <table>
            <thead>{item.data.headers.map((r, i) => cells(r, i, "th"))}</thead>
            <tbody>{item.data.rows.map((r, i) => cells(r, i, "td"))}</tbody>
          </table>
        ) : item.kind === "chart" ? (
          <>
            <b>Accessible chart text</b>
            <p>{item.data.accessible_text || item.text}</p>
          </>
        ) : (
          item.text
        )}
      </div>
      <div className="savings">
        <div className="row">
          <strong>{item.slice_savings_percent}% fewer text tokens</strong>
          <small>
            {item.slice_tokens} / {item.full_tokens}
          </small>
        </div>
        <progress value={item.slice_tokens} max={item.full_tokens} />
        <p>
          Slice text vs. all readable text ·{" "}
          {item.token_method === "cl100k_base"
            ? "cl100k_base"
            : "estimated counts"}{" "}
          · excludes API metadata
        </p>
      </div>
      {!!wire && (
        <div className="meter">
          <div className="row">
            <strong>Full response cost</strong>
            <strong>{wire.toLocaleString()} tokens</strong>
          </div>
          <p>
            {history.filter(Boolean).length} displayed JSON responses with
            evidence and metadata.{" "}
            {saved >= 0
              ? saved.toFixed(1) + "% less than the full page text."
              : "This short page costs less to read in full."}
          </p>
        </div>
      )}
      {item.kind === "section" && (
        <>
          <h4>Check an exact quote</h4>
          <form
            className="ask"
            onSubmit={(e) => {
              e.preventDefault();
              verify(claim);
            }}
          >
            <input
              placeholder="Paste a complete sentence from the source"
              aria-label="Exact quote"
              required
              value={claim}
              maxLength={2400}
              onChange={(e) => setClaim(e.target.value)}
            />
            <button className="minor" disabled={busy != null}>
              Check
              <ShieldCheck />
            </button>
          </form>
          {item.claim_supported !== null && claim === item.lastClaim && (
            <p role="status">
              {item.claim_supported
                ? "Exact sentence found in this slice."
                : "No exact sentence found. Claim dropped."}
            </p>
          )}
        </>
      )}
    </section>
  );
}
export default function Home() {
  const [query, setQuery] = useState("Northwind Cloud"),
    [mode, setMode] = useState("sample"),
    [role, setRole] = useState("engineering"),
    [fresh, setFresh] = useState("any");
  const [hist, setHist] = useState([]),
    [busy, setBusy] = useState(null),
    [err, error] = useState(""),
    [dialog, setDialog] = useState(""),
    [question, setQuestion] = useState(""),
    [direct, setDirect] = useState(""),
    [ask, setAsk] = useState(""),
    [health, setHealth] = useState(null);
  const did = useRef(false),
    area = useRef(null),
    input = useRef(null);
  const [found, page, item] = hist,
    stage = Math.max(0, hist.length - 1);
  function focusArea() {
    if (
      area.current?.getBoundingClientRect().top < 0 ||
      window.innerWidth < 720
    )
      area.current.scrollIntoView({ block: "start" });
  }
  async function run(i, path, body, isDirect = false) {
    if (i === 0) setHist([]);
    setBusy(i);
    error("");
    try {
      let out = await post(path, body);
      if (i === 1) setQuestion(body.query);
      if (i === 2) out.lastClaim = body.claim;
      setHist(
        i === 0
          ? [out]
          : i === 1
            ? [isDirect ? null : found, out]
            : [found, page, out],
      );
      if (i > 0) focusArea();
    } catch (e) {
      error(e.message);
    } finally {
      setBusy(null);
    }
  }
  function find(
    refresh = false,
    newRole = role,
    newMode = mode,
    newTime = fresh,
  ) {
    if (!query.trim()) return input.current.focus();
    run(0, "find", {
      query: query.trim(),
      role: newRole,
      mode: newMode,
      freshness: newTime,
      refresh,
    });
  }
  useEffect(() => {
    if (did.current) return;
    did.current = true;
    fetch(api + "/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth({ status: "offline" }));
    find();
  }, []);
  function inspect(url, q = found?.query) {
    run(1, "inspect", { url, query: q });
  }
  function open(id, claim) {
    run(2, "open", { url: page.url, slice_id: id, claim });
  }
  function back(i) {
    setHist(hist.slice(0, i + 1));
    error("");
    focusArea();
  }
  function change(m) {
    if (m === mode) return;
    setMode(m);
    setHist([]);
    error("");
    if (m === "sample") {
      setQuery("Northwind Cloud");
      setFresh("any");
      run(0, "find", {
        query: "Northwind Cloud",
        role,
        mode: "sample",
        freshness: "any",
      });
    }
    input.current.focus();
    input.current.select();
  }
  const titles = ["Ranked sources", "Inspect page", "Source evidence"];
  return (
    <>
      <header>
        <div className="wrap row">
          <div className="logo">
            <img src="/brand.svg" width="39" height="39" alt="" />
            Sift<span>Agent search</span>
          </div>
          <div className="actions">
            <span className={"health " + (health?.status === "ok" ? "on" : "")}>
              {health
                ? health.status === "ok"
                  ? health.hosted_mode === "sample" ? "Public sample demo" : "Engine online"
                  : "Offline"
                : "Connecting"}
            </span>
            <button
              className="nav"
              onClick={() => {
                setDirect("");
                setAsk(mode === "sample" ? "" : query);
                setDialog("Inspect a URL");
              }}
              disabled={busy != null || health?.hosted_mode === "sample"}
              title={health?.hosted_mode === "sample" ? "Public demo uses fictional sample pages" : undefined}
            >
              <Link2 />
              Inspect a URL
            </button>
            <a
              className="nav"
              href={api + "/docs"}
              target="_blank"
              rel="noreferrer"
            >
              <BookOpen />
              API docs
              <ArrowUpRight size={14} />
            </a>
          </div>
        </div>
      </header>
      <main>
        <div className="hero">
          <div className="wrap">
            <img className="art" src="/layers.svg" alt="" />
            <h1>Search playground</h1>
            <p>
              Find the right source and open just the evidence your agent needs.
            </p>
            <div className="searchbox">
              <form
                className="search"
                onSubmit={(e) => {
                  e.preventDefault();
                  find();
                }}
              >
                <Search />
                <input
                  aria-label="Search query"
                  ref={input}
                  value={query}
                  placeholder="What should your agent find?"
                  maxLength={400}
                  onChange={(e) => setQuery(e.target.value)}
                  required
                />
                {query && (
                  <button
                    type="button"
                    aria-label="Clear search"
                    className="clear"
                    onClick={() => {
                      setQuery("");
                      input.current.focus();
                    }}
                  >
                    <X />
                  </button>
                )}
                <button className="go" disabled={busy != null}>
                  {busy === 0 ? (
                    <>
                      <LoaderCircle className="spin" />
                      Searching
                    </>
                  ) : (
                    <>
                      Find sources
                      <ArrowRight />
                    </>
                  )}
                </button>
              </form>
              <div className="options">
                <div className="roles">
                  <span className="label">Agent role</span>
                  {roles.map(([id, label, Icon]) => (
                    <button
                      key={id}
                      disabled={busy != null}
                      aria-pressed={role === id}
                      onClick={() => {
                        setRole(id);
                        if (query.trim()) find(false, id);
                      }}
                    >
                      <Icon />
                      {label}
                    </button>
                  ))}
                </div>
                <label className="time">
                  <Clock3 />
                  {times[fresh]}
                  <ChevronDown />
                  <select
                    aria-label="Freshness"
                    value={fresh}
                    disabled={busy != null}
                    onChange={(e) => {
                      setFresh(e.target.value);
                      if (query.trim()) find(false, role, mode, e.target.value);
                    }}
                  >
                    {Object.entries(times).map(([v, l]) => (
                      <option value={v} key={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="switch">
                  {[
                    ["sample", "Sample data", FlaskConical],
                    ["live", "Live web", Globe],
                  ].map(([key, name, I]) => (
                    <button
                      aria-pressed={mode === key}
                      key={key}
                      disabled={busy != null || (key === "live" && health?.hosted_mode === "sample")}
                      title={key === "live" && health?.hosted_mode === "sample" ? "Live search is available in the private hosted demo" : undefined}
                      onClick={() => change(key)}
                    >
                      <I />
                      {name}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
        <div className="wrap content" ref={area}>
          <div className="primary">
            <div className="row heading">
              {stage === 0 ? (
                <h2>
                  {titles[stage]}
                  {found && (
                    <span className="count">{found.results.length}</span>
                  )}
                </h2>
              ) : (
                <button
                  className="back"
                  onClick={() => back(found ? stage - 1 : stage === 1 ? -1 : 1)}
                  disabled={busy != null}
                >
                  <ChevronLeft />
                  {stage === 1
                    ? found
                      ? "Back to sources"
                      : "Back to search"
                    : "Page outline"}
                </button>
              )}
              {stage === 0 && found && (
                <button
                  className="refresh"
                  onClick={() => {
                    setQuery(found.query);
                    run(0, "find", {
                      query: found.query,
                      role: found.role,
                      mode: found.mode,
                      freshness: found.freshness,
                      refresh: true,
                    });
                  }}
                  disabled={busy != null}
                  title="Refresh results and revalidate pages"
                >
                  <RefreshCw />
                  Refresh
                </button>
              )}
              {stage === 1 && (
                <button
                  className="refresh"
                  disabled={busy != null}
                  onClick={() =>
                    run(1, "inspect", {
                      url: page.url,
                      query: question,
                      refresh: true,
                    })
                  }
                >
                  <RefreshCw />
                  Recheck page
                </button>
              )}
            </div>
            {err && (
              <div role="alert" className="error">
                <CircleAlert />
                {err}
              </div>
            )}
            {busy !== null && (
              <div className="panel empty" role="status">
                <LoaderCircle className="spin" />
                <h3>{steps[busy][0]}</h3>
                <p>Running {["find", "inspect", "open"][busy]}…</p>
              </div>
            )}
            {busy === null &&
              (item ? (
                <Evidence
                  history={hist}
                  item={item}
                  verify={(c) => open(item.slice_id, c)}
                  busy={busy}
                />
              ) : page ? (
                <Outline
                  page={page}
                  question={question}
                  setQuestion={setQuestion}
                  open={open}
                  inspect={inspect}
                  busy={busy}
                />
              ) : found ? (
                <Results
                  response={found}
                  onSelect={(url) => inspect(url)}
                  busy={busy}
                />
              ) : (
                <div className="panel empty">
                  <Globe />
                  <h3>
                    {mode === "live"
                      ? "Live web search"
                      : "Try the Northwind Cloud sample"}
                  </h3>
                  <p>
                    {mode === "live"
                      ? "Enter a query above to search public sources."
                      : "Explore fictional engineering, security and sales pages."}
                  </p>
                </div>
              ))}
          </div>
          <Trace
            history={hist}
            move={back}
            busy={busy}
            show={() => setDialog("Response JSON")}
          />
        </div>
      </main>
      <footer className="wrap">
        Sift · Hack the Flame 2.0{" "}
        <span>
          {mode === "sample"
            ? "Northwind Cloud is fictional."
            : "Public web sources"}{" "}
          Trust scores are heuristic.
        </span>
      </footer>
      {dialog && (
        <Dialog title={dialog} close={() => setDialog("")}>
          {dialog === "Response JSON" ? (
            <>
              <pre>
                {JSON.stringify(
                  hist[stage],
                  (k, v) =>
                    k === "wireTokens" || k === "lastClaim" ? undefined : v,
                  2,
                )}
              </pre>
              <Clip
                text={JSON.stringify(
                  hist[stage],
                  (k, v) =>
                    k === "wireTokens" || k === "lastClaim" ? undefined : v,
                  2,
                )}
              />
            </>
          ) : (
            <form
              className="direct"
              onSubmit={(e) => {
                e.preventDefault();
                setDialog("");
                setHist([]);
                setMode("live");
                setQuery(ask);
                run(1, "inspect", { url: direct, query: ask }, true);
              }}
            >
              <label>
                Public page URL
                <input
                  required
                  type="url"
                  placeholder="https://docs.python.org/3/tutorial/datastructures.html"
                  value={direct}
                  onChange={(e) => setDirect(e.target.value)}
                />
              </label>
              <label>
                Question
                <input
                  required
                  maxLength={400}
                  placeholder="How can I implement last-in-first-out behaviour?"
                  value={ask}
                  onChange={(e) => setAsk(e.target.value)}
                />
              </label>
              <button className="go">
                Inspect page
                <ArrowRight />
              </button>
            </form>
          )}
        </Dialog>
      )}
    </>
  );
}
