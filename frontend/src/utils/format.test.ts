import assert from "node:assert/strict";
import test from "node:test";
import { parseAdditionalUrlsInput } from "./format.ts";

test("parses numbered, bulleted, comma-separated, and newline-separated URLs", () => {
  const input = `
    1. https://www.infosys.com/investors/
    2) https://www.infosys.com/newsroom.html
    - https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm
    * example.com/about, • https://example.com/team
  `;

  const result = parseAdditionalUrlsInput(input);
  assert.deepEqual(result.invalidUrls, []);
  assert.equal(result.duplicateCount, 0);
  assert.deepEqual(result.validUrls, [
    "https://www.infosys.com/investors/",
    "https://www.infosys.com/newsroom.html",
    "https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
    "https://example.com/about",
    "https://example.com/team",
  ]);
});

test("removes duplicates including matches with primary website URL", () => {
  const input = `
    1. https://www.infosys.com/
    2. https://www.infosys.com/investors/
    3. https://www.infosys.com/investors
    - https://www.infosys.com/newsroom.html, https://www.infosys.com/newsroom.html
  `;

  const result = parseAdditionalUrlsInput(input, "https://www.infosys.com");
  assert.deepEqual(result.invalidUrls, []);
  assert.equal(result.duplicateCount, 3);
  assert.deepEqual(result.validUrls, [
    "https://www.infosys.com/investors/",
    "https://www.infosys.com/newsroom.html",
  ]);
});

test("rejects invalid URLs while preserving valid ones", () => {
  const input = `
    1. https://example.com/about
    2. ftp://files.example.com/doc
    3. not a valid url
  `;

  const result = parseAdditionalUrlsInput(input);
  assert.deepEqual(result.validUrls, ["https://example.com/about"]);
  assert.deepEqual(result.invalidUrls, [
    "ftp://files.example.com/doc",
    "not a valid url",
  ]);
});
