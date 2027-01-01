<script lang="ts">
	/* WHY NOT BITS-UI: the box is `Checkbox`, which is theirs, and the press is `Pressable`. */
	import Button from '$lib/components/common/Button.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';
	import { rowKey, type Missing } from '$lib/entity/tagger.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { GREYED } from '$lib/tips/greyed';

	interface Props {
		names: Missing[];
		chosen?: Missing[];
	}

	let { names, chosen = $bindable([]) }: Props = $props();

	const KINDS: { kind: string; label: string; icon: IconName }[] = [
		{ kind: 'person', label: 'People', icon: 'person' },
		{ kind: 'tag', label: 'Tags', icon: 'shoppingmode' },
		{ kind: 'site', label: 'Sites', icon: 'public' }
	];

	const picked = $derived(new Set(chosen.map(rowKey)));

	const groups = $derived(
		[
			...KINDS.map((one) => ({
				...one,
				rows: names.filter((row) => row.kind === one.kind)
			})),
			{
				kind: 'other',
				label: 'Other',
				icon: 'box' as IconName,
				rows: names.filter((row) => !KINDS.some((one) => one.kind === row.kind))
			}
		].filter((group) => group.rows.length > 0)
	);

	function toggle(row: Missing): void {
		chosen = picked.has(rowKey(row))
			? chosen.filter((one) => rowKey(one) !== rowKey(row))
			: [...chosen, row];
	}

	function setGroup(rows: Missing[], on: boolean): void {
		const theirs = new Set(rows.map(rowKey));
		const rest = chosen.filter((one) => !theirs.has(rowKey(one)));
		chosen = on ? [...rest, ...rows] : rest;
	}

	function allOf(rows: Missing[]): boolean {
		return rows.every((row) => picked.has(rowKey(row)));
	}
</script>

<section class="creates">
	<p class="lede">
		The stash-box lists <strong>{counted(names.length)}</strong>
		{names.length === 1 ? "entry that isn't" : "entries that aren't"} in your library yet. Select the
		ones you want to create.
	</p>

	<div class="both">
		<Hint
			onlyWhy
			heading="Select all"
			sentence={chosen.length === names.length ? GREYED.allSelected : ''}
		>
			<Button
				type="button"
				tone="ghost"
				disabled={chosen.length === names.length}
				onclick={() => (chosen = [...names])}
			>
				Select all
			</Button>
		</Hint>
		<Hint onlyWhy heading="Clear" sentence={chosen.length > 0 ? '' : GREYED.nothingSelected}>
			<Button
				type="button"
				tone="ghost"
				disabled={chosen.length === 0}
				onclick={() => (chosen = [])}
			>
				Clear
			</Button>
		</Hint>
		<span class="tally">{chosen.length} of {names.length} would be created</span>
	</div>

	{#each groups as group (group.kind)}
		<div class="group">
			<p class="heading">
				<Icon name={group.icon} size={16} />
				<span>{group.label}</span>
				<span class="count">{counted(group.rows.length)}</span>
				<Button type="button" tone="ghost" onclick={() => setGroup(group.rows, !allOf(group.rows))}>
					{allOf(group.rows) ? 'Clear' : 'Select all'}
				</Button>
			</p>
			<ul class="names">
				{#each group.rows as row (rowKey(row))}
					<li>
						<Pressable
							class="one"
							feedback="wash"
							radius="sm"
							aria-pressed={picked.has(rowKey(row))}
							aria-label={picked.has(rowKey(row))
								? `Don't create ${row.name}`
								: `Create ${row.name}`}
							onclick={() => toggle(row)}
						>
							<Checkbox state={picked.has(rowKey(row)) ? 'on' : 'off'} mark />
							<span class="who" class:on={picked.has(rowKey(row))}>{row.name}</span>
						</Pressable>
					</li>
				{/each}
			</ul>
		</div>
	{/each}
</section>

<style>
	.creates {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.lede {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.both {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.tally {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.group {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.heading {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-label);
	}

	.count {
		margin-inline-end: auto;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.names {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr));
		gap: 0 var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.names :global(.one) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		inline-size: 100%;
		padding: var(--space-1) var(--space-2);
		text-align: start;
	}

	.who {
		min-inline-size: 0;
		overflow-wrap: anywhere;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.who.on {
		color: var(--sift-ink);
	}
</style>
