<script lang="ts">
	/* WHY NO HOVER: the one hover rule dresses the shared button, whose motion is its own. */
	/* NOT ON THE GALLERY: it is `display: none` unless the root carries `data-window="overlaid"`, which only the packaged desktop shell ever stamps. */

	import Logo from '$lib/components/Logo.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { bridge } from '$lib/bridge';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import { session } from '$lib/shell/session.svelte';
	import { updates } from '$lib/shell/updates.svelte';
	import { rail } from './rail-state.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { GREYED } from '$lib/tips/greyed';

	let { arrows = false }: { arrows?: boolean } = $props();

	const inTheApp = bridge.canDressTitleBar();

	const waiting = $derived(arrows && inTheApp && session.isAdmin && updates.waiting);

	interface WindowHistory extends EventTarget {
		readonly canGoBack: boolean;
		readonly canGoForward: boolean;
	}

	let canGoBack = $state(false);
	let canGoForward = $state(false);

	$effect(() => {
		if (!arrows || !inTheApp) return;
		const entries = (window as unknown as { navigation?: WindowHistory }).navigation;
		if (!entries) {
			canGoBack = canGoForward = true;
			return;
		}
		const read = () => {
			canGoBack = entries.canGoBack;
			canGoForward = entries.canGoForward;
		};
		read();
		entries.addEventListener('currententrychange', read);
		return () => entries.removeEventListener('currententrychange', read);
	});
</script>

<div class="window-bar">
	{#if arrows && inTheApp}
		<div class="arrows" class:tight={rail.iconsOnly} role="group" aria-label="Back and forward">
			<Hint heading="Back" sentence={canGoBack ? '' : GREYED.noPageBack} placement="bottom">
				<Button
					tone="ghost"
					icon="arrow_back"
					aria-label="Back"
					disabled={!canGoBack}
					onclick={() => history.back()}
				/>
			</Hint>
			<Hint
				heading="Forward"
				sentence={canGoForward ? '' : GREYED.noPageForward}
				placement="bottom"
			>
				<Button
					tone="ghost"
					icon="arrow_forward"
					aria-label="Forward"
					disabled={!canGoForward}
					onclick={() => history.forward()}
				/>
			</Hint>
		</div>
	{/if}
	<span class="lockup" aria-hidden="true"><Logo variant="lockup" height={16} /></span>

	{#if waiting}
		<span class="update">
			<Tooltip label="Sift {updates.state?.latest_version} is available" placement="bottom">
				<Button
					tone="ghost"
					shape="circle"
					icon="upgrade"
					aria-label="Open Updates and Info: Sift {updates.state?.latest_version} is available"
					onclick={() => openSettings('updates', 'updates.version')}
				/>
			</Tooltip>
		</span>
	{/if}
	<span class="controls"></span>
</div>

<style>
	.window-bar {
		display: none;
	}

	:global(:root[data-window='overlaid']) .window-bar {
		display: flex;
		align-items: center;
		justify-content: center;
		position: fixed;
		inset-block-start: 0;
		inset-inline: 0;
		z-index: var(--z-window-chrome);
		block-size: var(--window-chrome);
		--captions: calc(100vw - env(titlebar-area-width, 100vw));
		background: var(--sift-surface-1);
		-webkit-app-region: drag;
		app-region: drag;
	}

	.lockup {
		display: flex;
	}

	:global(:root[data-window='overlaid']) .window-bar :global(.logo) {
		color: var(--sift-ink-2);
	}

	:global(:root[data-window='overlaid']) .arrows {
		--arrow-lead: 13px;
		position: absolute;
		inset-block: 0;
		inset-inline-start: calc(var(--space-3) + var(--space-2) - var(--arrow-lead));
		translate: 0 2px;
		display: flex;
		align-items: center;
		gap: var(--space-1);
		-webkit-app-region: no-drag;
		app-region: no-drag;
	}

	:global(:root[data-window='overlaid']) .arrows.tight {
		inset-inline-start: 0;
		inline-size: var(--rail-width-collapsed);
		justify-content: center;
		gap: 0;
	}

	:global(:root[data-window='overlaid']) .arrows.tight :global(.btn) {
		--arrow-tight: calc(var(--rail-width-collapsed) / 2 - var(--space-1));
		inline-size: var(--arrow-tight);
	}

	:global(:root[data-window='overlaid']) .controls {
		position: absolute;
		inset-block: 0;
		inset-inline-end: 0;
		inline-size: var(--captions);
		-webkit-app-region: no-drag;
		app-region: no-drag;
	}

	:global(:root[data-window='overlaid']) .update {
		position: absolute;
		inset-block: 0;
		inset-inline-end: var(--captions);
		display: flex;
		align-items: center;
		-webkit-app-region: no-drag;
		app-region: no-drag;
	}

	:global(:root[data-window='overlaid']) .update :global(.btn.ghost),
	:global(:root[data-window='overlaid']) .update :global(.btn.ghost:hover:not(:disabled)) {
		color: var(--sift-accent-text);
	}
</style>
