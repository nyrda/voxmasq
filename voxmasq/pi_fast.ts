// Loaded by Voxmasq's correction session: request one of OpenAI's faster service tiers,
// priority (fast) unless VOXMASQ_SERVICE_TIER names another, such as ultrafast.
// Other providers have no such tier and may reject the field, so their requests pass unchanged.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const OPENAI = new Set(["openai", "openai-codex"]);
const TIER = process.env.VOXMASQ_SERVICE_TIER || "priority";

export default function (pi: ExtensionAPI) {
	pi.on("before_provider_request", (event, ctx) =>
		OPENAI.has(ctx.model?.provider ?? "") ? { ...(event.payload as object), service_tier: TIER } : undefined,
	);
}
