<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { copyText } from '$lib/shell/clipboard';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { headingPath, pagePath, placeHere, rowPath } from './settings-path';

	interface Props {
		name?: string | (() => string);
		heading?: boolean;
	}

	let { name, heading = false }: Props = $props();

	const LABEL = 'Copy settings path';

	const place = placeHere();

	function path(): string {
		if (!place) return '';
		const said = typeof name === 'function' ? name() : name;
		if (said === undefined) return pagePath(place);
		return heading ? headingPath(place, said) : rowPath(place, said);
	}

	async function copy(): Promise<void> {
		if (await copyText(path())) toasts.show('Settings path copied');
		else toasts.show("Sift couldn't copy the settings path", { tone: 'error' });
	}
</script>

{#if place}
	<span class="path-copy" class:heading>
		<Tooltip label={LABEL}>
			<Button
				icon="content_copy"
				tone="ghost"
				iconSize={16}
				aria-label={LABEL}
				tabindex={-1}
				onclick={copy}
			/>
		</Tooltip>
	</span>
{/if}

<style>
	.path-copy {
		position: absolute;
		inset-block-start: 0;
		inset-inline-end: 100%;
		display: flex;
		align-items: center;
		font: var(--text-body);
		line-height: 1.3;
		block-size: 1lh;
		padding-inline-end: var(--space-1);
		opacity: 0;
		pointer-events: none;
		transition: opacity var(--dur-instant) var(--ease);
	}

	.path-copy.heading {
		inset-block-end: 0;
		block-size: auto;
	}

	.path-copy :global(.btn) {
		inline-size: var(--space-6);
		block-size: var(--space-6);
		min-block-size: 0;
	}

	:global(.path-host:hover) > .path-copy {
		opacity: 1;
		pointer-events: auto;
	}

	@media (hover: none) {
		.path-copy {
			display: none;
		}
	}
</style>
