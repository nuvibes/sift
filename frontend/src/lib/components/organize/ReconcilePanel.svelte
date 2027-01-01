<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { decided } from '$lib/organize/organize.svelte';
	import { fields } from '$lib/entity/records.svelte';
	import {
		boxesOf,
		disagreementsOf,
		problemFrom,
		settle,
		type Disagreement
	} from '$lib/entity/reconcile.svelte';

	interface Props {
		subject: string;
		localId: string;
		onchange?: (waiting: number, boxes: string[]) => void;
		onwritten?: () => void;
	}

	let { subject, localId, onchange, onwritten }: Props = $props();

	let items = $state<Disagreement[]>([]);
	let failed = $state<string | null>(null);

	const sending = new Set<string>();

	let generation = 0;

	$effect(() => {
		void load();
	});

	function key(one: Disagreement): string {
		return `${one.subject}:${one.local_id}:${one.box_id}:${one.key}`;
	}

	async function load() {
		const mine = ++generation;
		failed = null;
		try {
			const found = await disagreementsOf(subject, localId);
			if (mine !== generation) return;
			items = found.filter((one) => !sending.has(key(one)));
		} catch (error) {
			if (mine !== generation) return;
			items = [];
			failed = problemFrom(error);
		}
		onchange?.(items.length, boxesOf(items));
	}

	function choose(one: Disagreement, takeTheirs: boolean) {
		const id = key(one);
		if (sending.has(id)) return;
		sending.add(id);
		const at = items.findIndex((row) => key(row) === id);
		items = items.filter((row) => key(row) !== id);
		failed = null;
		onchange?.(items.length, boxesOf(items));
		void send(one, takeTheirs, at);
	}

	async function send(one: Disagreement, takeTheirs: boolean, at: number) {
		const id = key(one);
		try {
			const done = await settle(one, takeTheirs);
			const wrote = (done.fields ?? 0) > 0;
			if (wrote) onwritten?.();
			const said = done.pieces?.length ? done.pieces : done.said || saidOf(one, takeTheirs);
			decided(said, done.decision_id ?? null, {
				after: async () => {
					await load();
					if (wrote) onwritten?.();
				}
			});
			await load();
		} catch (error) {
			if (one.subject === subject && one.local_id === localId) {
				if (!items.some((row) => key(row) === id)) {
					const place = at < 0 ? items.length : Math.min(at, items.length);
					items = [...items.slice(0, place), one, ...items.slice(place)];
				}
				failed = problemFrom(error);
				onchange?.(items.length, boxesOf(items));
			}
		} finally {
			sending.delete(id);
		}
	}

	function saidOf(one: Disagreement, takeTheirs: boolean): string {
		const field = labelOf(one).toLowerCase();
		return takeTheirs
			? `Used ${one.box_name}'s ${field} for ${one.name}: ${theirsOf(one)}, instead of ${mineOf(one)}`
			: `Kept your ${field} for ${one.name}: ${mineOf(one)}, not ${one.box_name}'s ${theirsOf(one)}`;
	}

	function labelOf(one: Disagreement): string {
		return fields.one(one.subject, one.key)?.label ?? one.key;
	}

	function mineOf(one: Disagreement): string {
		return one.mine_said ?? short(one.mine);
	}

	function theirsOf(one: Disagreement): string {
		return one.theirs_said ?? short(one.theirs);
	}

	function short(value: unknown): string {
		if (value === null || value === undefined || value === '') return 'nothing';
		if (Array.isArray(value)) return value.map((one) => String(one)).join(', ') || 'nothing';
		return String(value);
	}
</script>

<section class="pile" aria-label="Details that don't match a stash-box">
	<Problem message={failed} />

	{#if items.length === 0}

	{:else}
		<table>
			<thead>
				<tr>
					<th scope="col">Field</th>
					<th scope="col">Stash-box</th>
					<th scope="col">Yours</th>
					<th scope="col">Theirs</th>
					<th scope="col"></th>
				</tr>
			</thead>
			<tbody>
				{#each items as one (key(one))}
					<tr>
						<th scope="row">{labelOf(one)}</th>
						<td><Chip size="sm" tone="quiet" inert>{one.box_name}</Chip></td>
						<td class="value">{mineOf(one)}</td>
						<td class="value">{theirsOf(one)}</td>
						<td class="acts">
							<div class="both">
								<Button type="button" tone="quiet" onclick={() => choose(one, false)}>
									Keep yours
								</Button>
								<Button type="button" tone="primary" onclick={() => choose(one, true)}>
									Use theirs
								</Button>
							</div>
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{/if}
</section>

<style>
	.pile {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	table {
		inline-size: 100%;
		border-collapse: collapse;
	}

	th,
	td {
		padding-block: var(--space-3);
		padding-inline-end: var(--space-3);
		text-align: start;
		vertical-align: middle;
		white-space: nowrap;
	}

	th:last-child,
	td:last-child {
		padding-inline-end: 0;
	}

	thead th {
		font: var(--text-label);
		color: var(--sift-ink-3);
		padding-block: var(--space-1);
	}

	thead tr > * {
		border-block-end: 1px solid var(--sift-line);
	}

	tbody tr + tr > * {
		border-block-start: 1px solid var(--sift-line);
	}

	tbody th {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.value {
		color: var(--sift-ink);
		font: var(--text-body);
		white-space: normal;
		overflow-wrap: anywhere;
	}

	.acts {
		text-align: end;
	}

	.both {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-2);
	}
</style>
