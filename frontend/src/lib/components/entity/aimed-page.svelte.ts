import type { AimedAt } from '$lib/library/aimed-drop.svelte';

interface PageAim {
	kind: AimedAt;
	id: string;
	name: string;
}

let aim = $state<PageAim | null>(null);

export function aimPageAt(at: PageAim | null): void {
	aim = at;
}

export function pageAim(): PageAim | null {
	return aim;
}
