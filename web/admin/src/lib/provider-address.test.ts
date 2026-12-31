import { describe, expect, it } from "vitest";
import { splitAddress } from "./provider-address";

describe("splitAddress", () => {
  it("takes the server's name and the path from a web address", () => {
    expect(splitAddress("https://ae.api.openai.com/v1")).toEqual({
      endpoint_host: "ae.api.openai.com",
      base_path: "/v1",
      plain_http: false,
    });
    expect(splitAddress("  http://test-model:8010/v1/ ")).toEqual({
      endpoint_host: "test-model:8010",
      base_path: "/v1",
      plain_http: true,
    });
    expect(splitAddress("https://example.openai.azure.com")).toEqual({
      endpoint_host: "example.openai.azure.com",
      base_path: "",
      plain_http: false,
    });
  });
  it("accepts a name without https in front", () => {
    expect(splitAddress("ollama:11434/v1")).toEqual({
      endpoint_host: "ollama:11434",
      base_path: "/v1",
      plain_http: false,
    });
  });
  it("refuses what is no address, or carries a user, query or other scheme", () => {
    for (const text of [
      "",
      "https://",
      "ftp://x.example.com",
      "https://me@x.example.com",
      "https://x.example.com/?a=1",
    ])
      expect(splitAddress(text)).toBeNull();
  });
});
