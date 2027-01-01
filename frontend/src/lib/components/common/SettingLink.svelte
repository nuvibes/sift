<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'SettingLink',
		category: 'primitive',
		role: 'a link to a setting that lands on its row and rings it',
		basis: 'site:<a>',
		states: ['default', 'hover']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: it is an anchor. */

	import type { Snippet } from 'svelte';
	import { openSettings, opensHere } from '$lib/settings-ui/settings-view';
	import { resolveAddress, settingsPath } from '$lib/settings-ui/sections';

	interface Props {
		section: string;
		setting?: string;
		find?: string;
		before?: (go: () => void) => void;
		children: Snippet;
	}

	let { section, setting, find, before = (go) => go(), children }: Props = $props();

	const to = $derived({ ...resolveAddress(section, setting), find });
	const href = $derived(settingsPath(to));

	function follow(event: MouseEvent) {
		if (!opensHere(event)) return;
		event.preventDefault();
		before(() => openSettings(section, setting, undefined, find));
	}
</script>

<a class="setting-link word-link" {href} onclick={follow}>
	<span>{@render children()}</span>
</a>

<style>
	.setting-link {
		color: var(--sift-accent-text);
		text-decoration: none;
		text-underline-offset: 2px;
		border-radius: var(--radius-sm);
		transition: color var(--dur-instant) var(--ease);
	}

	.setting-link:hover,
	.setting-link:focus-visible {
		text-decoration: underline;
	}
</style>
