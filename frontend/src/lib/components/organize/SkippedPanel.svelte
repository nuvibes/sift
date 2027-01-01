<script lang="ts">
	import ActionBar from '$lib/components/common/ActionBar.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import { onRecord } from '$lib/shell/when';
	import { libraryChanges } from '$lib/library/changes.svelte';
	import { answered } from '$lib/organize/organize.svelte';
	import { formatBytes } from '$lib/settings-ui/maintenance-state.svelte';
	import { Refused, explain, type Skipped } from '$lib/settings-ui/refused.svelte';
	import { momentary } from '$lib/tips/greyed';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { pressTask, taskList } from '$lib/jobs/tasks.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';

	const refused = new Refused();

	let problem = $state<string | undefined>(undefined);

	const REMOVED = 'removed_from_sift';
	let picked = $state<Set<string>>(new Set());
	let everyRemoved = $state(false);
	const pickedCount = $derived(everyRemoved ? refused.removedCount : picked.size);

	function keyOf(rootId: string, one: Skipped): string {
		return `${rootId}\n${one.rel_path}`;
	}

	const pickedBytes = $derived.by(() => {
		let bytes = 0;
		let known = 0;
		for (const root of refused.leftAlone)
			for (const one of root.rejections)
				if (one.reason === REMOVED && (everyRemoved || picked.has(keyOf(root.root_id, one)))) {
					bytes += one.size_bytes;
					known += 1;
				}
		return known === pickedCount ? bytes : undefined;
	});

	const nameOf = (path: string) => path.split(/[\\/]/).at(-1) ?? path;

	function pick(rootId: string, one: Skipped, on: boolean) {
		const next = new Set(picked);
		if (on) next.add(keyOf(rootId, one));
		else next.delete(keyOf(rootId, one));
		picked = next;
		everyRemoved = false;
	}

	function letGo() {
		picked = new Set();
		everyRemoved = false;
	}

	async function sayNext(what: string) {
		await taskList.ensure();
		const waits = taskList.row('scan')?.when === 'press';
		toasts.show(
			waits
				? `Sift tries ${what} again during the next scan, which starts when you click Scan now`
				: `Sift tries ${what} again during the next scan`,
			waits
				? { action: { label: 'Scan now', run: () => void pressTask('scan', 'now') } }
				: { tone: 'success' }
		);
	}

	async function bringBackPicked() {
		const what =
			picked.size === 1 && !everyRemoved
				? nameOf([...picked][0].split('\n')[1])
				: filesSaid(pickedCount);
		const files = [...picked].map((key) => {
			const [root_id, rel_path] = key.split('\n');
			return { root_id, rel_path };
		});
		problem = await refused.bringBack(files, everyRemoved);
		if (problem === undefined) void sayNext(what);
		letGo();
		answered.changed();
	}

	$effect(() => {
		void libraryChanges.generation;
		void refused.loadRefused();
	});

	async function letThrough(rootId: string, one: Skipped) {
		problem = await refused.allow(rootId, one.rel_path);
		if (problem === undefined) void sayNext(nameOf(one.rel_path));
		answered.changed();
	}

	function on(seconds: number): string {
		return onRecord(seconds);
	}
</script>

<section>
	<Problem
		failure={problem === undefined ? refused.failure : null}
		message={problem ?? refused.rereadProblem}
	/>

	{#if refused.loading && !refused.loaded}
		<PanelLoading of="rows" />
	{:else if !refused.loaded}
		<Problem
			failure={refused.failure}
			message="Sift couldn't load skipped files. Reload the page to try again."
		/>
	{:else if refused.skippedCount === 0}
		<Empty scope="page" icon="rule_folder" title="Nothing skipped">
			No skipped files. Files Sift can't import and files you removed from Sift appear here.
		</Empty>
	{:else}
		{#each refused.leftAlone as root (root.root_id)}
			<div class="in-root"><SectionHeading band level={2}>{root.root_name}</SectionHeading></div>
			<DataRows
				items={root.rejections}
				key={(one: Skipped) => one.rel_path}
				label="Skipped in {root.root_name}"
			>
				{#snippet row(one: Skipped)}
					<DataRow compact selected={everyRemoved && one.reason === REMOVED}>
						{#if one.reason === REMOVED}
							<Checkbox
								state={everyRemoved || picked.has(keyOf(root.root_id, one)) ? 'on' : 'off'}
								onchange={(next) => pick(root.root_id, one, next === 'on')}
								label="Select {one.rel_path}"
							/>
						{/if}
						<span class="path">{one.rel_path}</span>
						<span class="why">
							{explain(one.reason, one.detected, one.rel_path)}, last seen {on(one.last_seen_at)}
						</span>
						{#snippet trailing()}
							<span class="data">{formatBytes(one.size_bytes)}</span>
						{/snippet}
						{#snippet actions()}
							<Button
								tone="ghost"
								disabled={momentary(refused.busy)}
								onclick={() => letThrough(root.root_id, one)}
								aria-label="Try again with {one.rel_path} in the next scan"
							>
								Try again
							</Button>
						{/snippet}
					</DataRow>
				{/snippet}
			</DataRows>
		{/each}
	{/if}
	{#if refused.loaded && refused.hiddenLeftOut}
		<p class="left-out">Unlock Hidden to include hidden files you removed from Sift.</p>
	{/if}
</section>

<ActionBar
	count={pickedCount}
	noun="file"
	total={refused.removedCount}
	size={pickedBytes}
	takesAll
	onselectall={async () => {
		everyRemoved = true;
	}}
	onclear={letGo}
>
	{#snippet actions()}
		<Button
			tone="primary"
			disabled={momentary(refused.busy)}
			onclick={() => void bringBackPicked()}
		>
			Try again
		</Button>
	{/snippet}
</ActionBar>

<style>
	.in-root {
		margin: var(--space-2) 0 var(--space-2);
	}

	.left-out {
		margin: var(--space-3) 0 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.data {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.path {
		overflow-wrap: anywhere;
		white-space: normal;
	}

	.why {
		display: block;
		margin-block-start: var(--space-1);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		overflow-wrap: anywhere;
		white-space: normal;
	}
</style>
