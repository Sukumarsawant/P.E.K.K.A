import test from "node:test";
import assert from "node:assert/strict";

import {
  getSpeechApiBaseUrl,
  checkBackendHealth,
  getVoiceStatus,
  runVoiceAgentBlob,
  transcribeAudioBlob,
} from "../lib/speechApi.js";

function withGlobals(overrides, fn) {
  const previousWindow = globalThis.window;
  const previousFetch = globalThis.fetch;
  globalThis.window = {
    setTimeout,
    clearTimeout,
    ...(overrides.window || {}),
  };
  if (overrides.fetch) {
    globalThis.fetch = overrides.fetch;
  }
  return Promise.resolve()
    .then(fn)
    .finally(() => {
      globalThis.window = previousWindow;
      globalThis.fetch = previousFetch;
    });
}

test("getSpeechApiBaseUrl falls back to loopback and trims trailing slashes", () => {
  const prev = process.env.NEXT_PUBLIC_SPEECH_API_URL;
  try {
    delete process.env.NEXT_PUBLIC_SPEECH_API_URL;
    assert.equal(getSpeechApiBaseUrl(), "http://127.0.0.1:8000");

    process.env.NEXT_PUBLIC_SPEECH_API_URL = "http://127.0.0.1:8010///";
    assert.equal(getSpeechApiBaseUrl(), "http://127.0.0.1:8010");
  } finally {
    if (prev === undefined) delete process.env.NEXT_PUBLIC_SPEECH_API_URL;
    else process.env.NEXT_PUBLIC_SPEECH_API_URL = prev;
  }
});

test("checkBackendHealth reports reachable and ready payload", async () => {
  await withGlobals(
    {
      fetch: async (url) => {
        assert.equal(url, "http://127.0.0.1:8000/health");
        return new Response(
          JSON.stringify({
            ready: true,
            model_status: "ready",
            model: "parakeet-tdt-0.6b-v2",
            error: null,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      },
    },
    async () => {
      const result = await checkBackendHealth({ timeoutMs: 500 });
      assert.equal(result.reachable, true);
      assert.equal(result.ready, true);
      assert.equal(result.modelStatus, "ready");
      assert.equal(result.model, "parakeet-tdt-0.6b-v2");
    }
  );
});

test("getVoiceStatus returns offline metadata without online fields", async () => {
  await withGlobals(
    {
      fetch: async (url) => {
        assert.equal(url, "http://127.0.0.1:8000/api/voice/status");
        return new Response(
          JSON.stringify({ ready: true, offline: true, listening: false }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      },
    },
    async () => {
      const status = await getVoiceStatus();
      assert.equal(status.offline, true);
      assert.equal(status.listening, false);
    }
  );
});

test("runVoiceAgentBlob rejects empty audio and posts valid audio to local engine", async () => {
  const emptyBlob = new Blob([], { type: "audio/webm" });
  await assert.rejects(() => runVoiceAgentBlob(emptyBlob), /empty/i);

  let postedFilename = null;
  await withGlobals(
    {
      fetch: async (url, init) => {
        assert.equal(url, "http://127.0.0.1:8000/api/voice/agent");
        assert.equal(init.method, "POST");
        const file = init.body.get("file");
        postedFilename = file.name;
        return new Response(
          JSON.stringify({
            transcript: "check system status",
            response_text: "CPU is 12%.",
            intent: { intent: "tool", tool: { name: "pekka_act" } },
            permission: { allowed: true },
            tool_result: { ok: true },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      },
    },
    async () => {
      const validBlob = new Blob(["fake-wav"], { type: "audio/wav" });
      const res = await runVoiceAgentBlob(validBlob);
      assert.equal(postedFilename, "pekka_recording.wav");
      assert.equal(res.success, true);
      assert.equal(res.text, "check system status");
      assert.equal(res.responseText, "CPU is 12%.");
    }
  );
});

test("transcribeAudioBlob parses local transcript response", async () => {
  await withGlobals(
    {
      fetch: async (url) => {
        assert.equal(url, "http://127.0.0.1:8000/api/transcribe");
        return new Response(
          JSON.stringify({
            success: true,
            text: "open downloads",
            language: "en",
            duration: 0.42,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      },
    },
    async () => {
      const validBlob = new Blob(["audio"], { type: "audio/webm" });
      const res = await transcribeAudioBlob(validBlob);
      assert.equal(res.success, true);
      assert.equal(res.text, "open downloads");
      assert.equal(res.duration, 0.42);
    }
  );
});
