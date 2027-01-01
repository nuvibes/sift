<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import FolderPicker from '$lib/library/FolderPicker.svelte';
	import type { Library } from '$lib/library/library.svelte';
	import { Picker } from '$lib/library/picker.svelte';
	import RuleFields from './RuleFields.svelte';
	import { MOVE_COPY, MoveRules, type Timing } from './move-rules.svelte';
	import type { Grants } from '$lib/library/grants-state.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	let {
		library,
		grants,
		picker,
		offer = false
	}: {
		library: Library;
		grants: Grants;
		picker: Picker;
		offer?: boolean;
	} = $props();

	const NAME = 'Add a folder';
	const SAID = 'Add a folder Sift imports and processes media from.';

	let addOpen = $state(false);
	let refused = $state<{ at: string | undefined; said: string } | undefined>(undefined);
	const addError = $derived(
		refused && picker.selected?.path === refused.at ? refused.said : undefined
	);

	const asksForRule = $derived(library.roots.length > 0 || library.hiddenLeftOut);
	const targets = new Picker();
	const rules = new MoveRules();
	let adding = $state<{ path: string; outside: boolean } | null>(null);
	let timing = $state<Timing>('finished');
	let checked = $state(true);
	let ruleError = $state<string | null>(null);
	let unread = $state<string | null>(null);
	let asked = '';
	const busy = $derived(library.busy || rules.busy);

	const adds = $derived(
		asksForRule
			? MOVE_COPY.next
			: phoneWidth.yes && picker.selected
				? `Add \u201c${picker.selected.name}\u201d`
				: 'Add folder'
	);

	let list = $state<HTMLElement | null>(null);
	$effect(() => {
		void picker.path;
		if (phoneWidth.yes && list) list.scrollTop = 0;
	});

	async function openAdd() {
		refused = undefined;
		adding = null;

		picker.scope = 'granted';
		await picker.openForSheet();
		addOpen = true;
	}

	function add(event: SubmitEvent) {
		event.preventDefault();
		const chosen = picker.selected;
		if (picker.loading || !chosen) return;
		void chose(chosen.path, picker.scope === 'machine');
	}

	async function chose(path: string, outside: boolean) {
		if (!asksForRule) return void (await addPath(path, outside));
		refused = undefined;
		timing = 'finished';
		checked = true;
		ruleError = null;
		rules.targetOutside = false;
		await targets.openForSheet();
		adding = { path, outside };
	}

	async function addWithRule(set: 'put' | 'addTargetAndPut', target = targets.selected?.path) {
		if (!adding || !target || busy) return;
		asked = target;
		const { path, outside } = adding;
		if (unread === null) {
			if (outside) await grants.ensure(path);
			const made = await library.addRootUnread(path);
			if ('refusal' in made) return refuse(made.refusal);
			unread = made.id;
		}
		ruleError = await rules[set](path, target, timing, checked);
		if (ruleError === null) await finish();
	}

	async function finish() {
		const path = adding?.path;
		const id = unread;
		if (!path) return;
		if (id === null) return void (await addPath(path, adding!.outside));
		unread = null;
		addOpen = false;
		await library.readRoot(id, path);
	}

	function refuse(said: string) {
		adding = null;
		refused = { at: picker.selected?.path, said };
	}

	function backToFolder() {
		if (unread === null && !busy) adding = null;
	}

	async function addPath(path: string, outside: boolean) {
		refused = undefined;
		if (outside) await grants.ensure(path);

		const refusal = await library.addRoot(path);
		if (refusal) {
			refuse(refusal);
			return;
		}
		addOpen = false;
	}
</script>

{#snippet press()}
	<Button tone={offer ? 'primary' : 'secondary'} icon="add" onclick={() => void openAdd()}>
		{NAME}
	</Button>
{/snippet}

{#if offer}
	{@render press()}
{:else}
	<LabelledRow id="library.add" label={NAME} help={SAID}>
		{@render press()}
	</LabelledRow>
{/if}

<Modal
	bind:open={addOpen}
	title={NAME}
	sheetClass="add-sheet"
	scrolls={false}
	held={adding !== null && busy}
	onback={adding && unread === null ? backToFolder : undefined}
	onOpenChange={(open) => {
		if (!open && unread !== null) void finish();
	}}
>
	{#if adding}
		{@render ruleStep(adding.path)}
	{:else}
		{@render folderStep()}
	{/if}
</Modal>

{#snippet ruleStep(path: string)}
	<div class="add rule-step">
		<Scroller viewportClass="rule-scroll">
			<div class="add-body">
				<div class="field">
					<SectionHeading level={3}>{MOVE_COPY.heading}</SectionHeading>
					<p class="help" id="move-rule-help">{MOVE_COPY.help}</p>
					<p class="from">{MOVE_COPY.from} <bdi>{path}</bdi></p>
				</div>
				<div class="field">
					<span class="to" id="add-rule-to">{MOVE_COPY.to}</span>
					<FolderPicker
						picker={targets}
						labelledBy="add-rule-to"
						describedBy="move-rule-help"
						explorer={(target) => void addWithRule('put', target)}
					/>
				</div>
				{#if targets.selected}
					<RuleFields bind:timing bind:checked />
				{:else}
					<MoreAbout text={`${MOVE_COPY.held} ${MOVE_COPY.kept}`} />
				{/if}
				{#if ruleError}
					<Problem message={ruleError} />
				{/if}
			</div>
		</Scroller>

		<div class="dialog-actions rule-actions">
			{#if unread === null}
				<span class="step-back">
					<Button tone="quiet" disabled={momentary(busy)} onclick={backToFolder}>
						{MOVE_COPY.back}
					</Button>
				</span>
			{/if}
			<Button tone="secondary" disabled={momentary(busy)} onclick={() => void finish()}>
				{MOVE_COPY.addWithout}
			</Button>
			{#if rules.targetOutside}
				<Button
					tone="secondary"
					icon="create_new_folder"
					disabled={momentary(busy)}
					onclick={() => void addWithRule('addTargetAndPut', asked)}
				>
					{MOVE_COPY.addTarget}
				</Button>
			{/if}
			<Hint
				onlyWhy
				heading={MOVE_COPY.addWith}
				sentence={targets.selected || targets.loading ? '' : GREYED.noFolder}
			>
				<Button
					tone="primary"
					icon="add"
					{busy}
					disabled={busy || targets.loading || !targets.selected}
					onclick={() => void addWithRule('put')}
				>
					{MOVE_COPY.addWith}
				</Button>
			</Hint>
		</div>
	</div>
{/snippet}

{#snippet folderStep()}
	<form onsubmit={add} class="add">
		<Scroller viewportClass="add-scroll" onviewport={(element) => (list = element)}>
			<div class="add-body">
				<div class="field">
					<FolderPicker
						{picker}
						device
						imports
						whole
						explorer={(path) => void chose(path, true)}
						labelledBy="picker-label"
						describedBy={addError ? 'picker-help picker-error' : 'picker-help'}
					/>
					<p class="help" id="picker-help">
						Select folders until you're in the one you want to add. Sift imports its files without
						moving them.
					</p>
					{#if addError}
						<Problem id="picker-error" message={addError} />
					{/if}
				</div>

				{#if picker.selected && !picker.writable}
					<p class="quiet">
						{picker.readOnlyMount
							? "This folder is read-only. You can see its files in Sift, but you can't move, rename or delete them."
							: "Sift doesn't have permission to change files in this folder. You can see them in Sift, but you can't move, rename or delete them."}
					</p>
				{/if}
			</div>
		</Scroller>

		<div class="dialog-actions">
			<Button onclick={() => (addOpen = false)}>Cancel</Button>
			<Hint
				onlyWhy
				heading={adds}
				sentence={picker.selected || picker.loading ? '' : GREYED.noFolder}
			>
				<Button
					type="submit"
					tone="primary"
					icon={asksForRule ? undefined : 'add'}
					disabled={library.busy || library.loading || picker.loading || !picker.selected}
				>
					<span class="adds">{adds}</span>
				</Button>
			</Hint>
		</div>
	</form>
{/snippet}

<style>
	:global(.add-sheet) {
		display: flex;
		flex-direction: column;
		block-size: min(80vh, 56rem);
	}

	.add {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		margin-block-start: var(--space-5);
		padding: var(--space-5);
		background: var(--sift-card);
		border: 1px solid transparent;
		border-radius: var(--radius-lg);
		max-inline-size: var(--reading-measure);
		flex: 1;
		min-block-size: 0;
	}

	.field {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.to {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.from {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
		overflow-wrap: anywhere;
	}

	.rule-actions {
		flex-wrap: wrap;
	}

	.step-back {
		flex-basis: 100%;
	}

	.rule-step :global(.rule-scroll) {
		padding-inline-end: var(--space-3);
	}

	.field .help {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.add-body {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.add :global(.scroll-root) {
		flex: 1;
		min-block-size: 0;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:global(.add-sheet) {
			block-size: 100%;
		}

		:global(.add-scroll) {
			padding-inline-end: var(--space-3);
		}

		.add {
			margin-block-start: 0;
			padding: 0;
			border: 0;
			background: none;
			max-inline-size: none;
		}

		.adds {
			display: block;
			max-inline-size: 50vw;
			overflow: hidden;
			white-space: nowrap;
			text-overflow: ellipsis;
		}
	}

	.dialog-actions {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
		padding-block-start: var(--space-3);
		border-block-start: 1px solid var(--sift-line);
	}
</style>
