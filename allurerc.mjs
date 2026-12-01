// Allure 3 report configuration: `make report` / `make serve` (npx allure …), and the CI pipeline.
// Docs: https://allurereport.org/docs/v3/configure/

/** True when the result carries the Allure label `tag` = `tag` (pytest markers become tags). */
const hasTag = (data, tag) => {
  const labels = data.labels ?? [];
  if (Array.isArray(labels)) {
    return labels.some((l) => l.name === "tag" && l.value === tag);
  }
  const value = labels.tag;
  return Array.isArray(value) ? value.includes(tag) : value === tag;
};

export default {
  name: "Runlist API tests (dev) · Python + Tavern",
  output: "./reports/allure-report",
  historyPath: "./reports/history.jsonl",
  // noise in this report
  hideLabels: ["thread", "host", "framework", "language", "package", "parentSuite", "suite", /^_/],
  categories: [
    {
      // known_issue("F-nn"): runs as a strict xfail; each one is described in docs/FINDINGS.md
      name: "Known API differences (docs/FINDINGS.md)",
      matchers: [(data) => hasTag(data, "known-issue")],
      groupBy: [{ label: "epic" }],
      groupByMessage: false,
      expand: true,
    },
    {
      name: "Product errors",
      matchers: { statuses: ["failed"] },
      groupBy: [{ label: "epic" }, "severity"],
      expand: true,
    },
    {
      name: "Test errors",
      matchers: { statuses: ["broken"] },
      groupBy: [{ label: "epic" }],
    },
  ],
  plugins: {
    awesome: {
      options: {
        reportLanguage: "en",
        singleFile: true,
        groupBy: ["epic", "feature", "story"],
      },
    },
  },
};
