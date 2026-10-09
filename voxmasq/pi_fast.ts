// Loaded by Voxmasq's correction session: request OpenAI's priority (fast) service tier.
// Other providers have no such tier and may reject the field, so their requests pass unchanged.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const OPENAI = new Set(["openai", "openai-codex"]);

export default function (pi: ExtensionAPI) {
	pi.on("before_provider_request", (event, ctx) =>
		OPENAI.has(ctx.model?.provider ?? "") ? { ...(event.payload as object), service_tier: "priority" } : undefined,
	);
}
