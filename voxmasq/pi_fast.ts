// Loaded by Voxmasq's correction session: request OpenAI's priority (fast) service tier.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function (pi: ExtensionAPI) {
	pi.on("before_provider_request", (event) => ({ ...(event.payload as object), service_tier: "priority" }));
}
