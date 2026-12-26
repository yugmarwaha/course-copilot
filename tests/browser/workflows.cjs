const { chromium } = require("playwright");
const assert = require("node:assert/strict");
(async () => {
  const b = await chromium.launch({ channel: "chrome", headless: true });
  const p = await b.newPage({ viewport: { width: 1280, height: 880 } });
  p.setDefaultTimeout(6500);
  const errs = [];
  p.on("pageerror", (e) => errs.push(e.message));
  p.on("response", (r) => {
    if (r.status() >= 400) errs.push(r.url() + " " + r.status());
  });
  await p.route("**/api/**", (r) =>
    r.continue({
      url: r.request().url().replace("127.0.0.1:5173", "127.0.0.1:8127"),
    }),
  );
  const btn = (name) => p.getByRole("button", { name, exact: true });
  const nav = async (name) =>
    p.locator("nav").getByText(name, { exact: true }).click();
  try {
    await p.goto("http://127.0.0.1:5173/");
    for (const theme of ["light", "dark"]) {
      await p.evaluate((t) => localStorage.setItem("theme", t), theme);
      for (const width of [375, 820, 1280]) {
        await p.setViewportSize({ width, height: 850 });
        for (const path of [
          "",
          "resources",
          "assignments",
          "planner",
          "chat",
          "quiz",
          "cards",
          "cheat-sheet",
          "integrations",
        ]) {
          await p.goto("http://127.0.0.1:5173/c/1/" + path);
          await p.waitForSelector("main h1");
          await p.waitForTimeout(120);
          const appearance = await p.evaluate(async () => {
            await document.fonts.ready;
            const heading = document.querySelector("main h1");
            const logo = document.querySelector(".brand img");
            return [
              document.documentElement.classList.contains("dark"),
              document.fonts.check('650 15px "DM Sans"') &&
                getComputedStyle(heading).fontFamily.includes("DM Sans"),
              logo.naturalWidth > 0 &&
                logo.src === document.querySelector('link[rel="icon"]').href,
              Math.abs(
                heading.getBoundingClientRect().left -
                  document.querySelector(".topbar .dot").getBoundingClientRect()
                    .left,
              ) < 2,
            ];
          });
          assert.deepEqual(
            appearance.slice(0, 3),
            [theme === "dark", true, true],
            path,
          );
          if (width === 1280)
            assert.equal(appearance[3], true, "Misaligned heading on " + path);
          assert.equal(
            await p.evaluate(
              () => document.documentElement.scrollWidth > innerWidth,
            ),
            false,
            theme + " " + width + " " + path,
          );
        }
      }
    }
    console.log("54 layout checks passed");
    await nav("Overview");
    await btn("New course").click();
    await p.getByLabel("Course name").fill("Ecology");
    await btn("jade").click();
    await btn("Create course").click();
    await p.getByRole("heading", { name: "Ecology" }).waitFor();
    await nav("Study plan");
    await p.locator(".weekstrip button").nth(1).click();
    await btn("Show all dates").click();
    assert.equal(
      await p.locator(".weekstrip button[aria-pressed=true]").count(),
      0,
    );
    await p.getByLabel("Task name").fill("Read chapter 2");
    await btn("Add").click();
    await btn("Complete Read chapter 2").waitFor();
    await btn("Build my plan").click();
    await p.getByText("Prepare for Read chapter 2", { exact: true }).waitFor();
    await btn("Complete Read chapter 2").click();
    await btn("Reopen Read chapter 2").waitFor();
    const deckReads = [];
    const recordDeckReads = (r) => {
      if (r.method() === "GET" && /\/api\/(cards|study)(\?|$)/.test(r.url()))
        deckReads.push(r.url());
    };
    p.on("request", recordDeckReads);
    await nav("Flashcards");
    await p.getByLabel("Question").fill("What feeds producers?");
    await p.getByLabel("Answer").fill("Sunlight");
    await btn("Add card").click();
    await btn("Show answer").click();
    await p.getByText("Sunlight").first().waitFor();
    await btn("Good · 1d").click();
    await p.getByText("All caught up").waitFor();
    p.off("request", recordDeckReads);
    assert.equal(deckReads.length, 1);
    assert.match(deckReads[0], /\/api\/cards$/);
    await nav("Integrations");
    const download = p.waitForEvent("download");
    await btn("Download .ics").click();
    assert.match((await download).suggestedFilename(), /^course-2.ics$/);
    await nav("Resources");
    await p
      .locator("input[type=file]")
      .first()
      .setInputFiles({
        name: "Ecology.md",
        mimeType: "text/markdown",
        buffer: Buffer.from("Photosynthesis uses light."),
      });
    await p.getByText("Ecology.md", { exact: true }).waitFor();
    const search = p.getByLabel("Search library");
    await search.fill("missing source");
    await p.getByText("No matching materials").waitFor();
    await search.press("Escape");
    await p.locator(".library summary").first().click();
    await btn("Reprocess").waitFor();
    await search.fill(" ecology ");
    await p.locator(".library summary").first().waitFor();
    await btn("Clear search").click();
    await nav("Ask Copilot");
    await p.getByText("Summarize the key concepts").click();
    assert.equal(
      await p
        .getByLabel("Ask a question")
        .evaluate((el) => el === document.activeElement),
      true,
    );
    await p
      .getByLabel("Ask a question")
      .fill("What is used in photosynthesis?");
    await btn("Send question").click();
    await p.getByText("Plants use light.", { exact: true }).waitFor();
    await btn("Source 1").click();
    await btn("Close source").click();
    await nav("Quizzes");
    await btn("Create quiz").click();
    await p.getByRole("button", { name: /A\s*Light/ }).click();
    await btn("Submit quiz").click();
    await p.getByText("1 of 1 correct").waitFor();
    await btn("Save as flashcard").click();
    await btn("Added to flashcards").waitFor();
    await nav("Cheat sheet");
    await p.getByLabel("Exam name").fill("Midterm");
    await btn("Generate entries").click();
    await btn("Pin").click();
    await p.reload();
    await btn("Unpin").waitFor();
    await p.locator(".switch").click();
    await p.locator(".dropdown a").first().click();
    await p.getByRole("heading", { name: "Original" }).waitFor();
    await nav("Resources");
    await p.waitForTimeout(350);
    assert.equal(await p.getByText("Ecology.md", { exact: true }).count(), 0);
    await nav("Flashcards");
    await p.getByText("Start your deck").waitFor();
    await nav("Study plan");
    await p.getByText("0 of 0 tasks").waitFor();
    await p.setViewportSize({ width: 375, height: 812 });
    await btn("Open menu").click();
    await p.locator(".switch").click();
    await p.locator(".dropdown a").last().click();
    await p.getByRole("heading", { name: "Ecology" }).waitFor();
    await btn("Open menu").click();
    await p.keyboard.press("Escape");
    await btn("Open menu").waitFor();
    assert.equal(
      await btn("Open menu").evaluate((el) => el === document.activeElement),
      true,
    );
    await btn("Open menu").click();
    await btn("Toggle theme").click();
    await nav("Study plan");
    await btn("Reopen Read chapter 2").waitFor();
    await p.waitForTimeout(400);
    await navMobile("Cheat sheet");
    await btn("Unpin").waitFor();
    async function navMobile(name) {
      await btn("Open menu").click();
      await nav(name);
    }
    assert.deepEqual(errs, []);
    console.log(
      "PASS cited chat, quiz review, pins, course creation, planning, completion, spaced recall, calendar, uploads, switching, isolation, theme, mobile",
    );
  } finally {
    await b.close();
  }
})();
