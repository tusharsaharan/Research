import { createFileRoute } from "@tanstack/react-router";
import { useCallback, useRef, useState, type ReactNode } from "react";
import { Page } from "../components/site/SiteChrome";
import {
  chatCompletion,
  compressText,
  streamChatCompletion,
  type CompressResponse,
  type GatewayMeta,
} from "../lib/gateway";
import { formatUsd } from "../lib/pricing";

export const Route = createFileRoute("/demo")({
  head: () => ({
    meta: [
      { title: "Gateway — Code-Mixed Gateway" },
      {
        name: "description",
        content:
          "Send a prompt through the gateway and see the compressed prompt, the routing decision and the cost of the call.",
      },
    ],
  }),
  component: DemoPage,
});

// The two Codeforces presets preserve the inputs from the Open R1 benchmark.
// Source: https://huggingface.co/datasets/open-r1/codeforces (CC BY 4.0).
const PRESETS = [
  {
    label: "Codeforces 465A",
    text:
      "title: inc ARG\n\ndescription: Sergey is testing a next-generation processor. Instead of bytes the processor works with memory cells consisting of n bits. These bits are numbered from 1 to n. An integer is stored in the cell in the following way: the least significant bit is stored in the first bit of the cell, the next significant bit is stored in the second bit, and so on; the most significant bit is stored in the n-th bit.\n\nNow Sergey wants to test the following instruction: \"add 1 to the value of the cell\". As a result of the instruction, the integer that is written in the cell must be increased by one; if some of the most significant bits of the resulting number do not fit into the cell, they must be discarded.\n\nSergey wrote certain values ​​of the bits in the cell and is going to add one to its value. How many bits of the cell will change after the operation?\n\ninput_format: The first line contains a single integer n (1 ≤ n ≤ 100) — the number of bits in the cell.\n\nThe second line contains a string consisting of n characters — the initial state of the cell. The first character denotes the state of the first bit of the cell. The second character denotes the second least significant bit and so on. The last character denotes the state of the most significant bit.\n\noutput_format: Print a single integer — the number of bits in the cell which change their state after we add 1 to the cell.\n\nnote: In the first sample the cell ends up with value 0010, in the second sample — with 0000.\n\nexamples: [{\"input\": \"4\\n1100\", \"output\": \"3\"}, {\"input\": \"4\\n1111\", \"output\": \"4\"}]\n\ntime_limit: 1.0\n\nmemory_limit: 256.0",
  },
  {
    label: "Codeforces 1325F",
    text:
      "title: Ehab's Last Theorem\n\ndescription: It's the year 5555. You have a graph, and you want to find a long cycle and a huge independent set, just because you can. But for now, let's just stick with finding either.\n\nGiven a connected graph with $$$n$$$ vertices, you can choose to either:\n\n- find an independent set that has exactly $$$\\lceil\\sqrt{n}\\rceil$$$ vertices.\n- find a simple cycle of length at least $$$\\lceil\\sqrt{n}\\rceil$$$.\n\nAn independent set is a set of vertices such that no two of them are connected by an edge. A simple cycle is a cycle that doesn't contain any vertex twice. I have a proof you can always solve one of these problems, but it's too long to fit this margin.\n\ninput_format: The first line contains two integers $$$n$$$ and $$$m$$$ ($$$5 \\le n \\le 10^5$$$, $$$n-1 \\le m \\le 2 \\cdot 10^5$$$) — the number of vertices and edges in the graph.\n\nEach of the next $$$m$$$ lines contains two space-separated integers $$$u$$$ and $$$v$$$ ($$$1 \\le u,v \\le n$$$) that mean there's an edge between vertices $$$u$$$ and $$$v$$$. It's guaranteed that the graph is connected and doesn't contain any self-loops or multiple edges.\n\noutput_format: If you choose to solve the first problem, then on the first line print \"1\", followed by a line containing $$$\\lceil\\sqrt{n}\\rceil$$$ distinct integers not exceeding $$$n$$$, the vertices in the desired independent set.\n\nIf you, however, choose to solve the second problem, then on the first line print \"2\", followed by a line containing one integer, $$$c$$$, representing the length of the found cycle, followed by a line containing $$$c$$$ distinct integers integers not exceeding $$$n$$$, the vertices in the desired cycle, in the order they appear in the cycle.\n\nnote: In the first sample:\n\nNotice that you can solve either problem, so printing the cycle $$$2-4-3-1-5-6$$$ is also acceptable.\n\nIn the second sample:\n\nNotice that if there are multiple answers you can print any, so printing the cycle $$$2-5-6$$$, for example, is acceptable.\n\nIn the third sample:\n\nexamples: [{\"input\": \"6 6\\n1 3\\n3 4\\n4 2\\n2 6\\n5 6\\n5 1\", \"output\": \"1\\n1 6 4\"}, {\"input\": \"6 8\\n1 3\\n3 4\\n4 2\\n2 6\\n5 6\\n5 1\\n1 4\\n2 5\", \"output\": \"2\\n4\\n1 5 2 4\"}, {\"input\": \"5 4\\n1 2\\n1 3\\n2 4\\n2 5\", \"output\": \"1\\n3 4 5\"}]\n\ntime_limit: 1.0\n\nmemory_limit: 256.0",
  },
  {
    label: "Support",
    text: "yaar mera hostel ka wifi slow hai, complaint kahan karun? kal se assignment submit karna hai",
  },
  {
    label: "Arithmetic",
    text: "arre yaar 15*8+22 ka answer kya hoga? exam me aaya tha, jaldi batao na",
  },
  {
    label: "Filler words",
    text: "hello sir, yaar matlab basically mera phone charge nahi ho raha hai, actually dekho na help chahiye tha please",
  },
  {
    label: "Protected spans",
    text: "yaar matlab mera email user@example.com par bhejo na, aur amount Rs. 2,500 ka check karo",
  },
] as const;

// Model output is markdown; the page shows plain text without emoji or bold markers.
function cleanAnswer(text: string): string {
  return text.replace(/[\p{Extended_Pictographic}\u{FE0F}\u{20E3}]/gu, "").replace(/\*\*/g, "");
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-border/60 py-2.5 last:border-b-0">
      <dt className="text-sm text-muted-foreground">{k}</dt>
      <dd className="font-mono text-sm text-foreground">{v}</dd>
    </div>
  );
}

function Panel({ n, title, children }: { n: string; title: string; children: ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card p-6">
      <p className="font-mono text-xs text-primary">{n}</p>
      <h2 className="mt-2 text-2xl">{title}</h2>
      <div className="mt-5">{children}</div>
    </div>
  );
}

function DemoPage() {
  const [input, setInput] = useState<string>(PRESETS[0].text);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [comp, setComp] = useState<CompressResponse | null>(null);
  const [meta, setMeta] = useState<GatewayMeta | null>(null);
  const [answer, setAnswer] = useState("");
  const abortRef = useRef<AbortController | null>(null);

  const run = useCallback(async () => {
    const text = input.trim();
    if (!text) {
      setError("Enter a prompt first.");
      return;
    }
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    setLoading(true);
    setError(null);
    setComp(null);
    setMeta(null);
    setAnswer("");

    try {
      const c = await compressText(text, "auto");
      if (ac.signal.aborted) return;
      setComp(c);

      let full = "";
      let gotMeta = false;
      for await (const chunk of streamChatCompletion(text)) {
        if (ac.signal.aborted) return;
        if (chunk.meta) {
          gotMeta = true;
          setMeta(chunk.meta);
        }
        if (chunk.content) {
          full += chunk.content;
          setAnswer(full);
        }
      }
      if (!gotMeta) {
        const res = await chatCompletion(text);
        if (ac.signal.aborted) return;
        setAnswer(res.choices[0]?.message.content ?? full);
        if (res.x_gateway) setMeta(res.x_gateway);
      }
    } catch (e) {
      if ((e as Error)?.name === "AbortError") return;
      setError(
        e instanceof Error
          ? `${e.message}. Is the gateway running on port 8000?`
          : "The gateway did not respond.",
      );
    } finally {
      if (!ac.signal.aborted) setLoading(false);
    }
  }, [input]);

  const origTokens = meta?.original_tokens ?? comp?.token_original;
  const compTokens = meta?.compressed_tokens ?? comp?.token_compressed;
  const compressed = meta?.compressed_prompt ?? comp?.compressed;
  const saved =
    origTokens && compTokens != null ? Math.round((1 - compTokens / origTokens) * 100) : null;

  return (
    <Page
      eyebrow="Gateway"
      title="Send a prompt through it"
      lede="The prompt is compressed, scored, routed to one of two models and priced. Each step is shown below."
    >
      <div className="rounded-xl border border-border bg-card">
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          rows={4}
          maxLength={4000}
          aria-label="Prompt"
          className="block w-full resize-y rounded-t-xl bg-transparent px-6 py-5 text-[15px] leading-relaxed outline-none placeholder:text-muted-foreground"
          placeholder="Type a question in English, Hindi or a mix of both"
        />
        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border px-6 py-4">
          <div className="flex flex-wrap gap-x-5 gap-y-2">
            {PRESETS.map((p) => (
              <button
                key={p.label}
                type="button"
                onClick={() => setInput(p.text)}
                className={`text-sm transition-colors hover:text-foreground ${input === p.text ? "text-foreground" : "text-muted-foreground"}`}
              >
                {p.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={run}
            disabled={loading}
            className="rounded-full bg-primary px-6 py-2.5 text-sm font-medium text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            {loading ? "Running" : "Run"}
          </button>
        </div>
      </div>

      {error ? (
        <p className="mt-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {error}
        </p>
      ) : null}

      <div className="mt-10 grid gap-5 lg:grid-cols-3">
        <Panel n="01" title="Compress">
          {compressed != null ? (
            <>
              <p className="rounded-lg bg-secondary/50 px-4 py-3 text-sm leading-relaxed">
                {compressed}
              </p>
              <dl className="mt-4">
                <Row k="Tokens in" v={String(origTokens)} />
                <Row k="Tokens out" v={String(compTokens)} />
                <Row k="Removed" v={saved != null ? `${saved}%` : "-"} />
              </dl>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">The compressed prompt appears here.</p>
          )}
        </Panel>

        <Panel n="02" title="Route">
          {meta ? (
            <>
              <p className="text-sm">
                {meta.laya_routing?.mode === "dry_run" ? "Mock route to " : "Sent to "}
                <span className="font-mono">{meta.model_routed}</span>
                <span className="text-muted-foreground"> ({meta.tier} tier)</span>
              </p>
              <dl className="mt-4">
                <Row k="Difficulty score" v={meta.difficulty_score.toFixed(3)} />
                <Row
                  k={meta.laya_routing?.mode === "dry_run" ? "Demo cutoff" : "Threshold"}
                  v={meta.conformal_threshold.toFixed(3)}
                />
                {meta.error_bound != null && (
                  <Row k="Error budget" v={`${(meta.error_bound * 100).toFixed(0)}%`} />
                )}
                {meta.laya_routing && (
                  <>
                    <Row
                      k={meta.laya_routing.mode === "shadow" ? "Laya shadow score" : "Laya dry-run score"}
                      v={meta.laya_routing.score?.toFixed(3) ?? "Unavailable"}
                    />
                    <Row
                      k="Laya suggestion"
                      v={`${meta.laya_routing.target_model} · ${meta.laya_routing.suggested_tier ?? "unavailable"}`}
                    />
                  </>
                )}
              </dl>
              <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
                {meta.laya_routing?.mode === "dry_run"
                  ? meta.laya_routing.score === null
                    ? "Laya was unavailable, so the demo used its premium fallback."
                    : meta.laya_routing.checkpoint === "laya-general-v1"
                      ? "This Laya checkpoint was tuned on programming, basic math, and routine conversation. Scores above 0.50 select the premium mock model."
                      : "Laya was evaluated on Codeforces programming problems. Scores above 0.50 select the premium mock model."
                  : "Scores above the threshold go to the large model."}
              </p>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">The routing decision appears here.</p>
          )}
        </Panel>

        <Panel n="03" title="Price">
          {meta ? (
            <>
              <p className="font-serif text-4xl">{formatUsd(meta.estimated_cost_usd)}</p>
              <p className="mt-1 text-sm text-muted-foreground">this call</p>
              <dl className="mt-4">
                <Row
                  k="Saved vs. full prompt on large model"
                  v={formatUsd(meta.estimated_cost_savings_usd)}
                />
                <Row k="Cost per 10,000 calls" v={formatUsd(meta.estimated_cost_usd * 10_000)} />
                <Row
                  k="Saved per 10,000 calls"
                  v={formatUsd(meta.estimated_cost_savings_usd * 10_000)}
                />
              </dl>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">The cost of the call appears here.</p>
          )}
        </Panel>
      </div>

      {answer ? (
        <section className="mt-10">
          <p className="font-mono text-xs uppercase tracking-[0.16em] text-muted-foreground">
            Answer
          </p>
          <p className="mt-3 max-w-3xl whitespace-pre-wrap text-[15px] leading-relaxed">
            {cleanAnswer(answer)}
          </p>
        </section>
      ) : null}
    </Page>
  );
}
