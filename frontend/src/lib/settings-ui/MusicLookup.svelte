<script lang="ts">
	import { onMount, type Snippet } from 'svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import FormCard from '$lib/components/common/FormCard.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import FieldRow from './FieldRow.svelte';
	import {
		jobChanges,
		libraryChanges,
		settingChanges,
		whenChanged
	} from '$lib/library/changes.svelte';
	import ActionRow from './ActionRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import RecognitionNote from './RecognitionNote.svelte';
	import { COPY as SITES } from './Sites.search';
	import { DIRECT, Tunnels } from './tunnels-state.svelte';
	import { COPY, LOOKUP_KEY, LOOKUP_ROUTE_KEY, MusicLookup } from './music-lookup.svelte';
	import { GREYED } from '$lib/tips/greyed';

	let { lookup = new MusicLookup(), when }: { lookup?: MusicLookup; when?: Snippet } = $props();

	const tunnels = new Tunnels();
	tunnels.follow();
	const ways = $derived([
		{ value: DIRECT, label: SITES.routing.direct },
		...tunnels.items.map((one) => ({ value: one.id, label: one.name }))
	]);

	let typed = $state('');

	const current = $derived(lookup.state);
	const switchEntry = $derived(lookup.entries[LOOKUP_KEY]);
	const routeEntry = $derived(lookup.entries[LOOKUP_ROUTE_KEY]);

	const status = $derived(
		!current?.on
			? COPY.status.off
			: !current.key_set
				? COPY.status.noKey
				: !current.key_ready
					? COPY.status.locked
					: COPY.status.on
	);

	onMount(() => {
		void lookup.load();
		void tunnels.load();
	});

	whenChanged(settingChanges, () => void lookup.load());
	whenChanged(jobChanges, () => void lookup.load());
	whenChanged(libraryChanges, () => void lookup.load());

	async function save(event: SubmitEvent) {
		event.preventDefault();
		const key = typed.trim();
		if (!key) return;
		typed = '';
		await lookup.setKey(key);
	}
</script>

{#if lookup.failed}
	<SettingGroup id="music.acoustid" heading={COPY.heading}>
		<Problem failure={lookup.failure} message={COPY.loadFailed} />
	</SettingGroup>
{:else if !current || !switchEntry}
	<Loading scope="part"><RowSkeleton look="setting" rows={2} /></Loading>
{:else}
	<SettingGroup id="music.acoustid">
		<SettingRow
			entry={switchEntry}
			value={current.on}
			showDisclosure={false}
			onchange={(next: unknown) => void lookup.turn(next === true)}
		/>
		<RecognitionNote
			{status}
			ready={current.on && current.key_set && current.key_ready}
			caution={current.on && !(current.key_set && current.key_ready)}
		>
			{#if switchEntry.disclosure}<p>{switchEntry.disclosure}</p>{/if}
		</RecognitionNote>

		{#if current.key_set}
			<LabelledRow id="music.acoustid-key" label={COPY.key.label} help={COPY.key.kept}>
				<div class="marks">
					{#if current.key_ready}
						<Badge state="done" label={COPY.key.saved} />
					{:else}
						<Badge state="failed" label={COPY.key.locked} />
					{/if}
					<Button
						tone="ghost"
						icon="delete"
						busy={lookup.busy}
						onclick={() => void lookup.deleteKey()}
					>
						{COPY.key.delete}
					</Button>
				</div>
			</LabelledRow>
			{#if !current.key_ready}
				<Problem message={COPY.key.lockedSays} />
			{/if}
		{:else}
			<FormCard onsubmit={save}>
				<FieldRow id="music.acoustid-key" label={COPY.key.label} help={COPY.key.help}>
					{#snippet control({ id, describedBy })}
						<TextInput {id} {describedBy} type="password" autocomplete="off" bind:value={typed} />
					{/snippet}
					{#snippet press()}
						<Hint onlyWhy heading={COPY.key.save} sentence={typed.trim() ? '' : GREYED.noKey}>
							<Button
								type="submit"
								tone="primary"
								icon="save"
								busy={lookup.busy}
								disabled={!typed.trim()}
							>
								{COPY.key.save}
							</Button>
						</Hint>
					{/snippet}
				</FieldRow>
			</FormCard>
		{/if}
		<Problem message={lookup.problem} />

		{#if current.key_set}
			<ActionRow
				id="music.acoustid-test"
				label={COPY.test.label}
				help={COPY.test.help}
				action={COPY.test.action}
				busy={lookup.testing}
				onclick={() => void lookup.test()}
			/>
			{#if lookup.tested?.ok}
				<p class="said"><Badge state="done" label={COPY.test.worked} /> {lookup.tested.said}</p>
			{:else if lookup.tested}
				<Problem message={lookup.tested.said} />
			{/if}
		{/if}
		{#if routeEntry}
			<LabelledRow id="music.lookup_route" label={routeEntry.label} help={routeEntry.help}>
				<Select
					label={routeEntry.label}
					value={current.route ?? DIRECT}
					options={ways}
					onValueChange={(next: string) => void lookup.route(next === DIRECT ? null : next)}
				/>
			</LabelledRow>
		{/if}
	</SettingGroup>
{/if}

{@render when?.()}

<style>
	.marks {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
	}

	.said {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		margin: var(--space-2) 0 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
