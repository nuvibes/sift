<script module lang="ts">
	/* WHY NOT BITS-UI: bits-ui has no badge, and there is nothing for it to have. */
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Badge',
		category: 'primitive',
		role: 'a word that states a status, in the color that status has',
		basis: 'own',
		states: ['ok', 'warn', 'bad', 'info', 'neutral', 'busy', 'wordless']
	} satisfies DesignEntry;

	import type { IconName } from '$lib/design/icons';

	export type BadgeState =
		| 'queued'
		| 'running'
		| 'paused'
		| 'done'
		| 'blocked'
		| 'quarantined'
		| 'canceled'
		| 'failed'
		| 'skipped';

	export const LABELS: Record<BadgeState, string> = {
		queued: 'Queued',
		running: 'In progress',
		paused: 'Paused',
		done: 'Done',
		blocked: 'Blocked',
		quarantined: 'Quarantined',
		canceled: 'Canceled',
		failed: 'Failed',
		skipped: 'Skipped'
	};

	const MARKS: Record<Exclude<BadgeState, 'running'>, { name: IconName; filled: boolean }> = {
		queued: { name: 'playlist_add_check', filled: false },
		paused: { name: 'pause', filled: false },
		done: { name: 'check_circle', filled: true },
		blocked: { name: 'do_not_disturb_on', filled: true },
		quarantined: { name: 'gpp_maybe', filled: true },
		canceled: { name: 'stop_circle', filled: false },
		failed: { name: 'cancel', filled: true },
		skipped: { name: 'skip_next', filled: false }
	};
</script>

<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import Spinner from './Spinner.svelte';

	interface Props {
		state: BadgeState;
		label?: string;
		icon?: IconName;
		iconFilled?: boolean;
		busy?: boolean;
		wordless?: boolean;
		plain?: boolean;
		wraps?: boolean;
	}

	let {
		state,
		label,
		icon,
		iconFilled,
		busy = false,
		wordless = false,
		plain = false,
		wraps = false
	}: Props = $props();

	const word = $derived(label ?? LABELS[state]);

	const mark = $derived.by(() => {
		if (busy || state === 'running') return null;
		const fallback = MARKS[state];
		return { name: icon ?? fallback.name, filled: iconFilled ?? (icon ? false : fallback.filled) };
	});
</script>

<span class="badge state-{state}" class:wordless class:plain class:wraps>
	{#if mark}
		<Icon name={mark.name} size={16} filled={mark.filled} />
	{:else}
		<Spinner size={10} />
	{/if}{#if wordless}<span class="unseen">{word}</span>{:else}<span class="word">
			{word}
		</span>{/if}
</span>

<style>
	.badge {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-1);
		line-height: 1;
		block-size: var(--chip-height-sm);
		padding-inline: var(--space-2);
		border-radius: var(--radius-full);
		font: var(--text-label);
		white-space: nowrap;
		flex: none;
		max-inline-size: 100%;
	}

	.word {
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.badge.wordless {
		padding-inline: var(--space-1);
		gap: 0;
	}

	.badge.wraps {
		block-size: auto;
		min-block-size: var(--chip-height-sm);
		padding-block: var(--space-half);
		white-space: normal;
	}

	.badge {
		background: var(--state-bg);
		color: var(--state-ink);
	}

	.badge.plain {
		background: none;
		padding-inline: 0;
	}
</style>
