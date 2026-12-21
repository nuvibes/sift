/* An update asked by the backend for an admin on another computer runs its installer with no
 * window; a failure after the stop puts the library back on the air (`main.ts`). */

import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  boot,
  LIBRARY,
  resetScene,
  scene,
  settle,
} from "../test/main-scene";

/* The real session has permission handlers; the scene's stand-in does not. */
vi.mock("./permissions", () => ({ guardPermissions: vi.fn() }));
vi.mock("./verbs", async (original) =>
  (await import("../test/main-scene")).doubles.verbs(original),
);
vi.mock("./backend", async (original) =>
  (await import("../test/main-scene")).doubles.backend(original),
);
vi.mock("./settings", async (original) =>
  (await import("../test/main-scene")).doubles.settings(original),
);
vi.mock("./firstrun", async (original) =>
  (await import("../test/main-scene")).doubles.firstrun(original),
);
vi.mock("./libraries", async (original) =>
  (await import("../test/main-scene")).doubles.libraries(original),
);
vi.mock("./browsers", async (original) =>
  (await import("../test/main-scene")).doubles.browsers(original),
);
vi.mock("./shelllink", async (original) =>
  (await import("../test/main-scene")).doubles.shelllink(original),
);
vi.mock("./machine", async (original) =>
  (await import("../test/main-scene")).doubles.machine(original),
);
vi.mock("./firewall", async (original) =>
  (await import("../test/main-scene")).doubles.firewall(original),
);
vi.mock("./update", async (original) =>
  (await import("../test/main-scene")).doubles.update(original),
);
vi.mock("./storage", async () =>
  (await import("../test/main-scene")).doubles.storage(),
);
vi.mock("./tray", async (original) =>
  (await import("../test/main-scene")).doubles.tray(original),
);
vi.mock("./shellpage", async (original) =>
  (await import("../test/main-scene")).doubles.shellpage(original),
);
vi.mock("./smoke", async () =>
  (await import("../test/main-scene")).doubles.smoke(),
);
vi.mock("./uninstall", async () =>
  (await import("../test/main-scene")).doubles.uninstall(),
);
vi.mock("./assets", async () =>
  (await import("../test/main-scene")).doubles.assets(),
);
vi.mock("./paths", async (original) =>
  (await import("../test/main-scene")).doubles.paths(original),
);
vi.mock("./log", async () =>
  (await import("../test/main-scene")).doubles.log(),
);


describe("an update asked from another computer", () => {
  it("starts the old library again when the silent installer will not start", async () => {
    await boot({ mode: "standalone", ...LIBRARY });
    const mine = scene.backends.at(-1);
    const before = scene.backends.length;
    scene.update = async (hooks) => {
      await hooks.beforeLaunch?.("0.1.300");
      return { ok: false, reason: "failed" };
    };

    const taken = await scene.link.update();
    await taken.after?.();
    await settle();

    expect(mine?.stopped).toBe(1);
    expect(scene.backends.length - before).toBe(1);
  });

  it("answers busy while an update is already under way, and stops nothing", async () => {
    await boot({ mode: "standalone", ...LIBRARY });
    const mine = scene.backends.at(-1);
    const before = scene.backends.length;
    let release: () => void = () => {};
    scene.update = () =>
      new Promise((done) => {
        release = () => done({ ok: false, reason: "none" });
      });

    const first = scene.link.update();
    await settle();
    expect(await scene.link.update()).toEqual({ answer: { ok: false, reason: "busy" } });
    release();
    expect((await first).answer).toEqual({ ok: false, reason: "none" });
    expect(mine?.stopped).toBe(0);
  });

  it("asks for the silent installer, and stops the backend only after answering", async () => {
    await boot({ mode: "standalone", ...LIBRARY });
    const mine = scene.backends.at(-1);
    const before = scene.backends.length;
    const seen: unknown[] = [];
    scene.update = async (hooks) => {
      seen.push((hooks as { silent?: boolean }).silent);
      await hooks.beforeLaunch?.("0.1.300");
      return { ok: true, version: "0.1.300" };
    };

    const taken = await scene.link.update();
    expect(taken.answer).toEqual({ ok: true, version: "0.1.300" });
    expect(mine?.stopped).toBe(0);
    await taken.after?.();
    await settle();

    expect(seen).toEqual([true]);
    expect(mine?.stopped).toBe(1);
    expect(scene.backends.length - before).toBe(0);
  });
});
