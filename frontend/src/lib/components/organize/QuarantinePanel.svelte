<script lang="ts">
	import { onRecord } from '$lib/shell/when';
	import Button from '$lib/components/common/Button.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import { libraryChanges } from '$lib/library/changes.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import { answered } from '$lib/organize/organize.svelte';
	import { formatBytes } from '$lib/settings-ui/maintenance-state.svelte';
	import { Refused, aboutQuarantined, type Quarantined } from '$lib/settings-ui/refused.svelte';
	import { momentary } from '$lib/tips/greyed';

	const refused = new Refused();

	let problem = $state<string | undefined>(undefined);
	let discarding = $state<Quarantined | null>(null);
	let discardOpen = $state(false);

	$effect(() => {
		void libraryChanges.generation;
		void refused.loadRefused();
	});

	function askToDiscard(one: Quarantined) {
		discarding = one;
		discardOpen = true;
	}

	async function doDiscard() {
		if (!discarding) return;
		problem = await refused.remove(discarding);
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

	<p class="rule">
		<Button tone="link" onclick={() => openSettings('maintenance', 'quarantine.keep_days')}>
			Choose how long to keep files
		</Button>
	</p>

	{#if refused.loading && !refused.loaded}
		<PanelLoading of="rows" />
	{:else if !refused.loaded}
		<Problem
			failure={refused.failure}
			message="Sift couldn't load quarantined files. Reload the page to try again."
		/>
	{:else if refused.moved.length === 0}
		<Empty scope="page" icon="shield" title="Nothing quarantined">
			Downloads that turned out not to be a photo or video appear here.
		</Empty>
	{:else}
		<DataRows items={refused.moved} key={(one: Quarantined) => one.id} label="Quarantined files">
			{#snippet row(one: Quarantined)}
				<DataRow compact>
					<span class="path">{one.original_name}</span>
					<span class="why">{aboutQuarantined(one, on(one.quarantined_at))}</span>
					{#snippet trailing()}
						<span class="data">{formatBytes(one.size_bytes)}</span>
					{/snippet}
					{#snippet actions()}
						<Button
							tone="danger-quiet"
							icon="delete"
							disabled={momentary(refused.busy)}
							onclick={() => askToDiscard(one)}
							aria-label="Delete {one.original_name} permanently"
						>
							Delete
						</Button>
					{/snippet}
				</DataRow>
			{/snippet}
		</DataRows>
	{/if}
</section>

<ConfirmDialog
	bind:open={discardOpen}
	title="Delete this file?"
	consequence={discarding
		? `This permanently deletes ${discarding.original_name} from the computer running Sift. The file isn't in your library.`
		: ''}
	confirmLabel="Delete permanently"
	destructive
	onconfirm={doDiscard}
/>

<style>
	.rule {
		margin: 0 0 var(--space-4);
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
