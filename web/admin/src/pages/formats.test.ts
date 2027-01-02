import { describe, expect, it } from "vitest";
import { choosesFormat, formatsFor, guessSpeaks } from "./formats";

describe("the format a connected model is sent in", () => {
  it("is Anthropic's for every chat model of an Anthropic account", () => {
    expect(formatsFor("anthropic", "chat", "openai")).toEqual(["messages"]);
    expect(choosesFormat("anthropic", "chat")).toBe(false);
  });
  it("is chosen on Microsoft Foundry, where GPT and Claude share one resource", () => {
    expect(choosesFormat("azure_foundry", "chat")).toBe(true);
    expect(formatsFor("azure_foundry", "chat", "anthropic")).toEqual(["messages"]);
    expect(formatsFor("azure_foundry", "chat", "openai")).toEqual(["chat_completions"]);
    expect(guessSpeaks("claude-opus-5-6")).toBe("anthropic");
    expect(guessSpeaks("gpt-5.6")).toBe("openai");
  });
  it("is OpenAI's chat format elsewhere, and embeddings for an embedding model", () => {
    expect(formatsFor("openai", "chat", "anthropic")).toEqual(["chat_completions"]);
    expect(formatsFor("azure_foundry", "embedding", "anthropic")).toEqual(["embeddings"]);
    expect(choosesFormat("azure_foundry", "embedding")).toBe(false);
  });
});
