<script lang="ts">
	/*
	 * Files in your own folders that Sift read, would not take, and left exactly where they were.
	 *
	 * The other half of the same refusal that fills Quarantine, and the two are apart because they
	 * have opposite answers to "where is my file". A quarantined file is in a folder of Sift's own
	 * and Sift may move it. One of these is untouched on somebody's own disk: Sift reads a library
	 * and does not rearrange it, so all that exists is a note saying it walked past.
	 *
	 * A file removed from Sift is listed here too, and Try again brings it back. Those rows can be
	 * picked, or all of them together, and brought back with one press.
	 *
	 * Which is why the only action here is Try again. There is nothing to delete (the file is
	 * not Sift's) and nothing to import, because letting one through does not push it past the
	 * gate. It forgets the refusal, and the next scan reads the file properly. A file that really is
	 * what Sift thought is refused again, which is the right answer for somebody who pressed this
	 * on a hunch.
	 *
	 * Grouped by folder, because the first thing somebody asks of a list of paths is which drive
	 * they are on.
	 */
	import {
		ActionBar,
		Button,
		Checkbox,
		DataRow,
		DataRows,
		Empty,
		Problem,
		SectionHeading
	} from '$lib/components/common';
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

	/* Removed files picked for one press, by folder and path; `everyRemoved` is the whole list's. */
	const REMOVED = 'removed_from_sift';
	let picked = $state<Set<string>>(new Set());
	let everyRemoved = $state(false);
	const pickedCount = $derived(everyRemoved ? refused.removedCount : picked.size);

	function keyOf(rootId: string, one: Skipped): string {
		return `${rootId}\n${one.rel_path}`;
	}

	/* How big the picked files are, read off their own rows: they are paths Sift no longer holds,
	 * so there is nothing to ask. None when a pick of every one reaches past the rows listed. */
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

	/** What the press came to: nothing is on the wall until a scan, which may wait to be pressed. */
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
		// The card's count and the record behind it both changed. Nothing else announces it.
		answered.changed();
	}

	/** When something happened, the way somebody reads a date. */
	function on(seconds: number): string {
		return onRecord(seconds);
	}
</script>

<section>
	<Problem
		failure={problem === undefined ? refused.failure : null}
		message={problem ?? refused.rereadProblem}
	/>

	<!-- No sentence here: the screen above draws the card's own, which says exactly this (see
	     `SkippedQueue.survey`), and one fact gets one wording. -->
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

	/* What the list above it leaves out, in quiet ink. */
	.left-out {
		margin: var(--space-3) 0 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.data {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	/* A row keeps its subject on one line, and cuts it there: a path and its sentence are read. */
	.path {
		overflow-wrap: anywhere;
		white-space: normal;
	}

	/* The sentence under a row's name. Inside the row's own subject rather than a snippet of its
	   own, because a `DataRow` has one subject and everything else about it is trailing or an
	   action, and a second line here is part of what the row IS about, not a figure beside it. */
	.why {
		display: block;
		margin-block-start: var(--space-1);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		overflow-wrap: anywhere;
		white-space: normal;
	}
</style>
