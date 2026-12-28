<script lang="ts">
	/* Move finished files: each folder's rule for where its files go once Sift has finished with
	   them, a press to move them now, and the sheet that sets one with the folder picker. */
	import { onMount } from 'svelte';
	import { Button, Field, MoreAbout, Problem, Select, Switch, Hint } from '$lib/components/common';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import FolderPicker from '$lib/library/FolderPicker.svelte';
	import { Picker } from '$lib/library/picker.svelte';
	import SettingGroup from '$lib/settings-ui/SettingGroup.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { MOVE_COPY, MoveRules, ruleHelp, type Timing } from './move-rules.svelte';
	import { GREYED } from '$lib/tips/greyed';

	const rules = new MoveRules();
	const picker = new Picker();

	let open = $state(false);
	/* Two steps over one picker: the folder whose files move, then where they go. */
	let step = $state<'from' | 'to'>('from');
	let from = $state('');
	/* Where the second step opened, and where it was left once walked on from there. */
	let toOpenedAt = '';
	let toLeftAt: string | null = null;
	let timing = $state<Timing>('finished');
	let checked = $state(true);
	let problem = $state<string | null>(null);

	onMount(() => void rules.load());
	whenChanged(settingChanges, () => void rules.load());

	async function begin() {
		step = 'from';
		from = '';
		toLeftAt = null;
		timing = 'finished';
		checked = true;
		problem = null;
		await picker.openForSheet();
		open = true;
	}

	/* The second step opens on the folder the first one's is in, so a target beside the source is
	   one press away and the source is not offered as its own target; gone back from and come to
	   again, it stands where it was left. */
	async function next(chosen = picker.selected?.path) {
		if (!chosen) return;
		const stoodIn = chosen === picker.selected?.path;
		from = chosen;
		problem = null;
		rules.targetOutside = false;
		step = 'to';
		if (toLeftAt !== null && toLeftAt !== chosen) {
			problem = await picker.standIn(toLeftAt);
			return;
		}
		toLeftAt = null;
		if (stoodIn) await picker.up();
		else await picker.open(picker.path || undefined);
		toOpenedAt = picker.path;
	}

	/* The two steps share one picker, and Next takes the folder it stands in: it goes back to the
	   source, or the folder the second step was left in would be taken for it. */
	async function back() {
		if (!picker.loading) toLeftAt = picker.path === toOpenedAt ? null : picker.path;
		step = 'from';
		problem = null;
		problem = await picker.standIn(from);
	}

	async function save(chosen = picker.selected?.path) {
		if (!chosen) return;
		problem = await rules.put(from, chosen, timing, checked);
		if (problem === null) open = false;
	}

	/* The folder to move to isn't a library folder yet: added the way Folders adds one, then saved. */
	async function addTarget() {
		const chosen = picker.selected?.path;
		if (!chosen) return;
		problem = await rules.addTargetAndPut(from, chosen, timing, checked);
		if (problem === null) open = false;
	}

	async function said(answer: Promise<string | null>, done?: string) {
		const refused = await answer;
		if (refused) toasts.show(refused, { tone: 'error' });
		else if (done) toasts.show(done, { tone: 'success' });
	}
</script>

<SettingGroup id="library.move_rules" heading={MOVE_COPY.heading} help={MOVE_COPY.help}>
	{#if rules.failed}
		<Problem message={rules.failed} />
	{/if}
	{#each rules.rules as rule (rule.id)}
		<LabelledRow label={rule.path} help={ruleHelp(rule)} wide>
			{#snippet foot()}
				{#if rule.said}
					<p class="said" class:waiting={rule.waiting}>{rule.said}</p>
				{/if}
			{/snippet}
			<div class="presses">
				<Button
					icon="drive_file_move"
					onclick={() => void said(rules.moveNow(rule.id), MOVE_COPY.queued)}
				>
					{MOVE_COPY.moveNow}
				</Button>
				<Button tone="quiet" icon="delete" onclick={() => void said(rules.remove(rule.id))}>
					{MOVE_COPY.remove}
				</Button>
			</div>
		</LabelledRow>
	{/each}
	<LabelledRow label={MOVE_COPY.add} help={MOVE_COPY.addHelp} wide>
		<div class="presses">
			{#if rules.rules.length > 1}
				<Button onclick={() => void said(rules.moveNow(), MOVE_COPY.queued)}>
					{MOVE_COPY.moveAll}
				</Button>
			{/if}
			<Button tone="secondary" icon="add" onclick={() => void begin()}>
				{MOVE_COPY.add}
			</Button>
		</div>
	</LabelledRow>
	<MoreAbout text={`${MOVE_COPY.held} ${MOVE_COPY.shared}`} />
</SettingGroup>

<!-- Each step leads with what it asks; what a rule can't do is under "More about this". -->
<Modal bind:open title={MOVE_COPY.add} sheetClass="move-rule-sheet">
	<div class="step">
		<p class="label" id="move-rule-picker">
			{step === 'from' ? MOVE_COPY.from : MOVE_COPY.to}
		</p>
		<p class="quiet" id="move-rule-help">
			{step === 'from' ? MOVE_COPY.fromHelp : MOVE_COPY.toHelp}
		</p>
		<FolderPicker
			{picker}
			labelledBy="move-rule-picker"
			describedBy="move-rule-help"
			explorer={(path) => void (step === 'from' ? next(path) : save(path))}
		/>
		{#if step === 'from'}
			<MoreAbout text={`${MOVE_COPY.held} ${MOVE_COPY.kept}`} />
		{:else}
			<Field label={MOVE_COPY.when}>
				{#snippet control({ id, describedBy })}
					<Select
						{id}
						{describedBy}
						value={timing}
						options={MOVE_COPY.timings}
						onValueChange={(value) => (timing = value === 'pressed' ? 'pressed' : 'finished')}
					/>
				{/snippet}
			</Field>
			<Field label={MOVE_COPY.checked} help={MOVE_COPY.checkedHelp}>
				{#snippet control({ id, describedBy })}
					<Switch {id} {describedBy} bind:checked />
				{/snippet}
			</Field>
			<MoreAbout text={MOVE_COPY.checkedMore} />
		{/if}
		{#if problem}
			<Problem message={problem} />
		{/if}
	</div>
	{#snippet footer({ Cancel })}
		<div class="buttons">
			{#if step === 'to'}
				<Button tone="quiet" onclick={() => void back()}>{MOVE_COPY.back}</Button>
				{#if rules.targetOutside}
					<Hint
						onlyWhy
						heading={MOVE_COPY.addTarget}
						sentence={picker.selected || picker.loading ? '' : GREYED.noFolder}
					>
						<Button
							tone="secondary"
							icon="create_new_folder"
							disabled={rules.busy || picker.loading || !picker.selected}
							onclick={() => void addTarget()}
						>
							{MOVE_COPY.addTarget}
						</Button>
					</Hint>
				{/if}
				<Hint
					onlyWhy
					heading={MOVE_COPY.save}
					sentence={picker.selected || picker.loading ? '' : GREYED.noFolder}
				>
					<Button
						disabled={rules.busy || picker.loading || !picker.selected}
						busy={rules.busy}
						onclick={() => void save()}
					>
						{MOVE_COPY.save}
					</Button>
				</Hint>
			{:else}
				<Cancel class="cancel">Cancel</Cancel>
				<Hint
					onlyWhy
					heading={MOVE_COPY.next}
					sentence={picker.selected || picker.loading ? '' : GREYED.noFolder}
				>
					<Button disabled={picker.loading || !picker.selected} onclick={() => void next()}>
						{MOVE_COPY.next}
					</Button>
				</Hint>
			{/if}
		</div>
	{/snippet}
</Modal>

<style>
	.presses {
		display: flex;
		gap: var(--space-2);
		justify-content: var(--row-pack, flex-end);
	}

	.said {
		margin: 0;
	}

	.said.waiting {
		color: var(--sift-warn);
	}

	.step {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	/* The picker's label as a field's label. */
	.label {
		margin: 0;
		font: var(--text-label);
		color: var(--sift-ink-2);
	}
</style>
