/** Which format a connected model is sent in. The Gateway finds the adapter by it, so it must fit the account. */

export type Speaks = "openai" | "anthropic";

/** Microsoft Foundry holds GPT and Claude side by side, so a person chooses there; elsewhere the account decides. */
export function choosesFormat(connection: string, kind: string | null): boolean {
  return connection === "azure_foundry" && kind !== "embedding";
}

/** A first choice for Foundry: a model named like Claude speaks Anthropic's format. */
export function guessSpeaks(name: string): Speaks {
  return name.startsWith("claude") ? "anthropic" : "openai";
}

export function formatsFor(connection: string, kind: string | null, speaks: Speaks): string[] {
  if (kind === "embedding") return ["embeddings"];
  if (connection === "anthropic" || (connection === "azure_foundry" && speaks === "anthropic"))
    return ["messages"];
  return ["chat_completions"];
}
