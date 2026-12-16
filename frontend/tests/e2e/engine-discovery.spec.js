import { expect, test } from "@playwright/test";

const catalogPath = "/api/v1/audio/engines";
const speechPath = "/api/v1/audio/speech";
const audio = Buffer.from(
  "UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQIAAAAAAA==",
  "base64",
);

const catalog = {
  engines: [
    {
      id: "macos-say",
      available: true,
      languages: ["de-DE", "en-US", "en-GB"],
      voices: {
        "de-DE": ["de-macos"],
        "en-US": ["en-us-macos"],
        "en-GB": ["en-gb-macos"],
      },
    },
    {
      id: "phonon",
      available: true,
      languages: ["de-DE", "en-US"],
      voices: {
        "de-DE": ["Henrik"],
        "en-US": ["default"],
      },
      q4_voices: {
        "de-DE": ["de-male", "de-female"],
        "en-US": ["en-male", "en-female"],
      },
    },
    {
      id: "unavailable-engine",
      available: false,
      languages: ["de-DE"],
      voices: { "de-DE": ["hidden-voice"] },
    },
  ],
};

async function open(page, catalogResponse = { json: catalog }) {
  await page.route("**/api/healthz", (route) =>
    route.fulfill({ json: { status: "ok" } }),
  );
  await page.route(`**${catalogPath}`, (route) =>
    route.fulfill(catalogResponse),
  );
  await page.addInitScript(() => {
    HTMLMediaElement.prototype.play = async function () {};
  });
  await page.goto("/");
  await expect(page.locator("#service-status")).toHaveText(
    " SERVICE CONNECTED",
  );
}

test("populates only available engines and filters choices by language", async ({
  page,
}) => {
  await open(page);
  const engine = page.getByRole("combobox", { name: "SPEECH ENGINE" });
  const voice = page.getByRole("combobox", { name: "VOICE" });

  expect(
    await engine
      .locator("option")
      .evaluateAll((options) => options.map((option) => option.value)),
  ).toEqual(["macos-say", "phonon"]);
  await expect(engine).toHaveValue("macos-say");
  expect(
    await voice
      .locator("option")
      .evaluateAll((options) => options.map((option) => option.value)),
  ).toEqual([""]);

  await page.locator("#language").selectOption("en-GB");
  expect(
    await engine
      .locator("option")
      .evaluateAll((options) => options.map((option) => option.value)),
  ).toEqual(["macos-say"]);
  expect(
    await voice
      .locator("option")
      .evaluateAll((options) => options.map((option) => option.value)),
  ).toEqual(["", "en-gb-macos"]);

  await page.locator("#language").selectOption("de-DE");
  expect(
    await engine
      .locator("option")
      .evaluateAll((options) => options.map((option) => option.value)),
  ).toEqual(["macos-say", "phonon"]);
  await engine.selectOption("phonon");
  expect(
    await voice
      .locator("option")
      .evaluateAll((options) => options.map((option) => option.value)),
  ).toEqual(["", "Henrik", "de-male", "de-female"]);
  expect(
    await voice
      .locator("option")
      .evaluateAll((options) => options.map((option) => option.textContent)),
  ).toEqual([
    "Engine default",
    "Henrik",
    "Male (German) [Q4]",
    "Female (German) [Q4]",
  ]);
  await expect(page.locator("#discovery-status")).toHaveText(
    "Speech options are ready.",
  );
});

test("filters Phonon voices by gender and exposes Q4 badges", async ({
  page,
}) => {
  let payload;
  await page.route(`**${speechPath}`, (route) => {
    payload = route.request().postDataJSON();
    return route.fulfill({
      contentType: "audio/wav",
      headers: { "X-Speech-Backend": "phonon", "X-Speech-Fallback": "false" },
      body: audio,
    });
  });
  await open(page);
  await page.locator("#language").selectOption("en-US");
  await page.locator("#engine").selectOption("phonon");

  expect(
    await page
      .locator("#voice option")
      .evaluateAll((options) => options.map((option) => option.value)),
  ).toEqual(["", "default", "en-male", "en-female"]);

  await page.locator("#gender").selectOption("male");
  expect(
    await page
      .locator("#voice option")
      .evaluateAll((options) => options.map((option) => option.value)),
  ).toEqual(["", "en-male"]);
  await expect(page.locator("#voice")).toContainText("[Q4]");
  await expect(page.locator("#voice")).toHaveValue("en-male");
  await page.locator("#speech-text").fill("Test male voice");
  await page.locator("#generate").click();
  await expect(page.locator("#speech-engine-disclosure")).toHaveText(
    "Actual engine: phonon. No fallback.",
  );
  expect(payload).toMatchObject({
    language: "en-US",
    model: "phonon",
    voice: "en-male",
  });

  await page.locator("#gender").selectOption("female");
  expect(
    await page
      .locator("#voice option")
      .evaluateAll((options) => options.map((option) => option.value)),
  ).toEqual(["", "en-female"]);
  await expect(page.locator("#voice")).toHaveValue("en-female");
  await page.locator("#speech-text").fill("Test female voice");
  await page.locator("#generate").click();
  await expect(page.locator("#speech-engine-disclosure")).toHaveText(
    "Actual engine: phonon. No fallback.",
  );
  expect(payload).toMatchObject({
    language: "en-US",
    model: "phonon",
    voice: "en-female",
  });
});

test("filters source-backed UK and German voices without guessing unknown genders", async ({ page }) => {
  const groups = {
    "en-GB": {
      female: ["6PWnV0Nq4wu7RVBT", "Freya", "Pippa", "Elodie-Rose", "Imogen", "Lottie", "Bryony"],
      male: ["Alfie", "Hugh", "Edwin", "Spencer", "Toby", "Teddy"],
    },
    "de-DE": {
      female: ["Nele", "Jette", "Annika", "Jule", "Lotta", "Josefine", "Svea"],
      male: ["Anton", "Mirko", "Mats", "Henrik", "Leon", "Mika"],
    },
  };
  const q4Voices = Object.fromEntries(Object.entries(groups).map(([locale, group]) => [
    locale, [...group.female, ...group.male, "unknown-female"],
  ]));
  const voiceMetadata = Object.fromEntries(Object.entries(groups).map(([locale, group]) => [
    locale,
    Object.fromEntries(Object.entries(group).flatMap(([gender, voices]) =>
      voices.map((voice) => [voice, {
        gender, name: voice === "6PWnV0Nq4wu7RVBT" ? "Maeve" : voice,
      }]),
    )),
  ]));
  await open(page, { json: { engines: [{
    id: "phonon", available: true, languages: ["en-GB", "de-DE"],
    voices: { "en-GB": ["default"], "de-DE": ["default"] },
    q4_voices: q4Voices, voice_metadata: voiceMetadata,
  }] } });

  for (const [locale, group] of Object.entries(groups)) {
    await page.locator("#language").selectOption(locale);
    await page.locator("#gender").selectOption("all");
    const options = () => page.locator("#voice option").evaluateAll(
      (items) => items.map((item) => item.value),
    );
    expect(await options()).toEqual(["", "default", ...q4Voices[locale]]);
    if (locale === "en-GB") {
      await expect(page.locator("#voice option[value='6PWnV0Nq4wu7RVBT']")).toHaveText("Maeve [Q4]");
    }
    for (const gender of ["female", "male"]) {
      await page.locator("#gender").selectOption(gender);
      expect(await options()).toEqual(["", ...group[gender]]);
    }
  }
});

test("does not guess genders when the metadata-aware catalog has no known voices", async ({ page }) => {
  await open(page, { json: { engines: [{
    id: "phonon", available: true, languages: ["de-DE"],
    voices: { "de-DE": ["unknown-female"] },
    q4_voices: {}, voice_metadata: {},
  }] } });
  await page.locator("#language").selectOption("de-DE");
  await page.locator("#gender").selectOption("female");
  expect(await page.locator("#voice option").evaluateAll(
    (items) => items.map((item) => item.value),
  )).toEqual([""]);
});

for (const [language, voice] of [["en-US", "default"], ["de-DE", "Henrik"]]) {
  test(`submits ${language} Phonon selection and discloses the actual engine`, async ({ page }) => {
    let payload;
    await page.route(`**${speechPath}`, (route) => {
      payload = route.request().postDataJSON();
      return route.fulfill({
        contentType: "audio/wav",
        headers: { "X-Speech-Backend": "phonon", "X-Speech-Fallback": "false" },
        body: audio,
      });
    });
    await open(page);
    await page.locator("#language").selectOption(language);
    await page.locator("#engine").selectOption("phonon");
    await page.locator("#voice").selectOption(voice);
    const text = "A".repeat(5001);
    await page.locator("#speech-text").fill(text);
    await page.locator("#generate").click();
    await expect(page.locator("#speech-engine-disclosure")).toHaveText(
      "Actual engine: phonon. No fallback.",
    );
    expect(payload).toMatchObject({ input: text, language, model: "phonon", voice });
  });
}

test("discovery failure displays a safe status and prevents submission", async ({
  page,
}) => {
  await open(page, {
    status: 503,
    json: { detail: "private upstream failure" },
  });
  await expect(page.locator("#discovery-status")).toHaveText(
    "Speech options are unavailable. Check the service connection and try again.",
  );
  await expect(
    page.getByRole("button", { name: "Generate speech" }),
  ).toBeDisabled();
  await expect(page.locator("#discovery-status")).not.toContainText(
    "private upstream failure",
  );
});

test("discovery authorization failure is distinct from an unavailable service", async ({
  page,
}) => {
  await open(page, { status: 401, json: { detail: "private auth failure" } });
  await expect(page.locator("#discovery-status")).toHaveText(
    "Discovery authorization failed.",
  );
});

test("discovery connectivity failure is distinct from an HTTP failure", async ({
  page,
}) => {
  await page.route(`**${catalogPath}`, (route) => route.abort("failed"));
  await page.route("**/api/healthz", (route) =>
    route.fulfill({ json: { status: "ok" } }),
  );
  await page.goto("/");
  await expect(page.locator("#discovery-status")).toHaveText(
    "Could not reach the speech service. Check the service connection and try again.",
  );
});

test("configuration does not collect backend credentials in the browser", async ({
  page,
}) => {
  await open(page);
  await page.getByRole("button", { name: "Configuration" }).click();
  await expect(page.locator("#operator-token")).toHaveCount(0);
  await expect(page.locator("#configuration-status")).toContainText(
    "Browser users do not enter or receive backend credentials.",
  );
});

test("an empty available catalog explains why submission is disabled", async ({
  page,
}) => {
  await open(page, { json: { engines: [] } });
  await expect(page.locator("#discovery-status")).toHaveText(
    "No speech engines are currently available.",
  );
  await expect(
    page.getByRole("button", { name: "Generate speech" }),
  ).toBeDisabled();
});

test("invalid catalog shape is distinct from an empty catalog", async ({ page }) => {
  await open(page, { json: { engines: "not-an-array" } });
  await expect(page.locator("#discovery-status")).toHaveText(
    "The speech service returned an invalid catalog.",
  );
});

test("legacy discovery omits selectors and submits backend defaults", async ({ page }) => {
  let speechPayload;
  await page.route(`**${catalogPath}`, (route) => route.fulfill({ status: 404 }));
  await page.route(`**${speechPath}`, async (route) => {
    speechPayload = route.request().postDataJSON();
    await route.fulfill({ contentType: "audio/wav", body: audio });
  });
  await page.route("**/api/healthz", (route) => route.fulfill({ json: { status: "ok" } }));
  await page.addInitScript(() => { HTMLMediaElement.prototype.play = async function () {}; });
  await page.goto("/");
  await expect(page.locator("#discovery-status")).toContainText("does not support discovery");
  await expect(page.locator("#engine")).toBeHidden();
  await page.getByRole("textbox", { name: "YOUR TEXT" }).fill("legacy");
  await page.getByRole("button", { name: "Generate speech" }).click();
  await expect.poll(() => speechPayload).toEqual({ input: "legacy", response_format: "mp3", speed: 1 });
});

test("submits selected engine and voice and preserves audio playback and download", async ({
  page,
}) => {
  await page.route(`**${speechPath}`, (route) =>
    route.fulfill({
      contentType: "audio/wav",
      body: audio,
    }),
  );
  await open(page);
  await page.locator("#language").selectOption("de-DE");
  await page
    .getByRole("combobox", { name: "SPEECH ENGINE" })
    .selectOption("phonon");
  await page.getByRole("combobox", { name: "VOICE" }).selectOption("Henrik");
  await page.locator("#format").selectOption("wav");
  await page.locator("#speed").fill("1.3");
  await page.getByRole("textbox", { name: "YOUR TEXT" }).fill("Guten Morgen");

  const pendingRequest = page.waitForRequest(`**${speechPath}`);
  await page.getByRole("button", { name: "Generate speech" }).click();
  const request = await pendingRequest;

  expect(request.method()).toBe("POST");
  expect(request.postDataJSON()).toEqual({
    input: "Guten Morgen",
    response_format: "wav",
    speed: 1.3,
    language: "de-DE",
    model: "phonon",
    voice: "Henrik",
  });
  await expect(
    page.getByRole("heading", { name: "Ready to listen." }),
  ).toBeVisible();
  await expect(page.locator("#audio-player")).toHaveAttribute("src", /^blob:/);
  await expect(page.locator("#download")).toHaveAttribute(
    "download",
    "speech.wav",
  );
  await expect(page.locator("#download")).toHaveAttribute("href", /^blob:/);
  await expect(page.locator("#generation-disclosure")).toHaveText(
    "This audio was generated by AI. Review applicable terms before sharing.",
  );
});
