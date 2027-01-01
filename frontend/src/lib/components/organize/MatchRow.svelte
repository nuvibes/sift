<script lang="ts">
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import { openAssetInstead } from '$lib/player/asset-view';
	import Icon from '$lib/components/Icon.svelte';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import { fields } from '$lib/entity/records.svelte';
	import type { Answer, FieldChange, Match } from '$lib/entity/tagger.svelte';

	interface Props {
		match: Match;
		taken: boolean;
		ontoggle: () => void;
		answers?: Record<string, Answer>;
		onanswer?: (key: string, answer: Answer) => void;
		settled?: boolean;
	}

	let { match, taken, ontoggle, answers = {}, onanswer, settled = false }: Props = $props();

	const answered = $derived(match.state === 'refused' ? 'Discarded' : 'Confirmed');

	function answerFor(change: FieldChange): Answer {
		return answers[change.key] ?? 'mine';
	}

	function keeps(change: FieldChange, side: 'mine' | 'theirs'): boolean {
		return answerFor(change) === side;
	}

	function press(change: FieldChange, side: 'mine' | 'theirs'): void {
		if (answerFor(change) === side) return;
		onanswer?.(change.key, side);
	}

	function outcome(change: FieldChange): string {
		return answerFor(change) === 'theirs' ? "using the stash-box's" : 'keeping yours';
	}

	function labelOf(field: string): string {
		return fields.one('asset', field)?.label ?? field;
	}

	function short(value: unknown): string {
		if (value === null || value === undefined || value === '') return 'nothing';
		if (Array.isArray(value)) return value.map(said).join(', ') || 'nothing';
		return said(value);
	}

	function said(value: unknown): string {
		if (value !== null && typeof value === 'object') {
			const entry = value as { handle?: unknown; site?: unknown; name?: unknown };
			if (typeof entry.handle === 'string' && entry.handle) {
				return typeof entry.site === 'string' && entry.site
					? `${entry.handle} on ${entry.site}`
					: entry.handle;
			}
			if (typeof entry.name === 'string' && entry.name) return entry.name;
		}
		return String(value);
	}

	function sureness(grade: Match['grade']): string {
		if (grade === 'certain') return 'Exact fingerprint';
		if (grade === 'likely') return 'Looks the same and is about as long';
		return "Looks the same, but Sift couldn't compare the length";
	}
</script>

<li class="row" class:left={!taken && !settled}>
	{#if settled}
		<Chip size="sm" tone={match.state === 'refused' ? 'quiet' : 'accent'} inert>{answered}</Chip>
	{:else}
		<Pressable
			class="tick"
			feedback="wash"
			radius="sm"
			aria-pressed={taken}
			aria-label={taken ? `Leave out ${match.record.name}` : `Include ${match.record.name}`}
			onclick={ontoggle}
		>
			<Checkbox state={taken ? 'on' : 'off'} mark />
		</Pressable>
	{/if}
	<Thumb
		kind="asset"
		id={match.asset_id}
		art={match.art}
		href="/asset/{match.asset_id}"
		onclick={(event) => openAssetInstead(event, match.asset_id)}
	/>
	<div class="what">
		<a
			class="name"
			href="/asset/{match.asset_id}"
			onclick={(event) => openAssetInstead(event, match.asset_id)}
		>
			{match.record.name}
		</a>
		<p class="where">
			<Chip size="sm" tone={match.grade === 'certain' ? 'accent' : 'quiet'} inert>
				{sureness(match.grade)}
			</Chip>
			<span class="box">{match.box_name}</span>
		</p>
		{#if match.changes.length > 0}
			<dl class="changes">
				{#each match.changes as change (change.key)}
					<dt>{labelOf(change.key)}</dt>
					<dd class:asked={change.outcome === 'conflict'}>
						{#if change.outcome === 'conflict' && onanswer}
							{#each [{ side: 'mine', value: change.mine, word: 'Keep' }, { side: 'theirs', value: change.theirs, word: 'Use' }] as one, at (one.side)}
								{#if at === 1}<Icon name="warning" size={16} />{/if}
								{@const on = keeps(change, one.side as 'mine' | 'theirs')}
								<Pressable
									class="side"
									feedback="wash"
									radius="sm"
									aria-pressed={on}
									aria-label="{one.word} {short(one.value)}"
									onclick={() => press(change, one.side as 'mine' | 'theirs')}
								>
									<Checkbox state={on ? 'on' : 'off'} mark />
									<span class:dropped={!on}>{short(one.value)}</span>
								</Pressable>
							{/each}
							<span class="note">{outcome(change)}</span>
						{:else if change.outcome === 'conflict'}
							<span class="dropped">{short(change.mine)}</span>
							<Icon name="warning" size={16} />
							<span class="dropped">{short(change.theirs)}</span>
							<span class="note">not changed, because the two values are different</span>
						{:else}
							<span>{short(change.theirs)}</span>
						{/if}
					</dd>
				{/each}
			</dl>
		{:else}
			<Empty scope="block">This match doesn't have any new details for your file.</Empty>
		{/if}
	</div>
</li>

<style>
	.row {
		display: flex;
		align-items: flex-start;
		gap: var(--space-3);
		padding: var(--space-3);
		border: 1px solid var(--sift-line);
		background: var(--sift-surface-2);
	}

	.row.left {
		opacity: 0.5;
	}

	.row.row :global(.tick) {
		display: flex;
		align-items: center;
		padding: var(--space-1);
	}

	.what {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-width: 0;
		flex: 1 1 auto;
	}

	.name {
		color: var(--sift-ink);
		font: var(--text-label);
		overflow-wrap: anywhere;
	}

	.where {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		margin: 0;
	}

	.box {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.changes {
		display: grid;
		grid-template-columns: minmax(6rem, max-content) 1fr;
		gap: var(--space-1) var(--space-3);
		margin: var(--space-1) 0 0;
	}

	.changes dt {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.changes dd {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		margin: 0;
		min-width: 0;
		overflow-wrap: anywhere;
		color: var(--sift-ink);
		font: var(--text-body-sm);
	}

	.changes dd > span {
		min-inline-size: 0;
	}

	.changes dd.asked {
		flex-wrap: wrap;
		row-gap: var(--space-1);
	}

	.dropped {
		color: var(--sift-ink-3);
		text-decoration: line-through;
	}

	.changes :global(.side) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-1) var(--space-2);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-md);
		color: var(--sift-ink);
		font: var(--text-body-sm);
	}

	.note {
		color: var(--sift-warn);
		font: var(--text-body-sm);
	}
</style>
