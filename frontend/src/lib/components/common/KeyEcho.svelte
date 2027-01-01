<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'KeyEcho',
		category: 'composition',
		role: 'the state a key just changed, shown for a moment over the picture it changed',
		basis: 'own',
		states: ['lit', 'unlit']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no behaviour to borrow. */

	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';
	import { arrive } from '$lib/shell/motion.svelte';

	interface Props {
		icon: IconName;
		label: string;
		muted?: boolean;
		detail?: string;
		press?: number;
	}

	let { icon, label, muted = false, detail, press = 0 }: Props = $props();

	const HOLD_MS = 900;

	let showing = $state(false);

	let seen: number | null = null;
	let timer: ReturnType<typeof setTimeout> | undefined;

	$effect(() => {
		const now = press;
		if (seen === null) {
			seen = now;
			return;
		}
		if (now === seen) return;
		seen = now;
		showing = true;
		clearTimeout(timer);
		timer = setTimeout(() => (showing = false), HOLD_MS);
	});

	$effect(() => () => clearTimeout(timer));
</script>

{#if showing}
	<div
		class="key-echo"
		class:unlit={muted}
		class:worded={detail !== undefined}
		role="status"
		aria-label={detail === undefined ? label : `${label} ${detail}`}
		transition:arrive={{ pace: 'fast' }}
	>
		<Icon name={icon} size={20} label="" />
		{#if detail !== undefined}
			<span class="detail" aria-hidden="true">{detail}</span>
		{/if}
	</div>
{/if}

<style>
	.key-echo {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-2);
		inline-size: var(--space-8);
		block-size: var(--space-8);
		border-radius: var(--radius-md);
		background: var(--sift-scrim-strong);
		color: var(--sift-ink);
		pointer-events: none;
	}

	.key-echo.worded {
		inline-size: auto;
		min-inline-size: var(--space-8);
		padding-inline: var(--space-3);
	}

	.detail {
		font: var(--text-label);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}

	.key-echo.unlit {
		color: var(--sift-ink-3);
	}
</style>
