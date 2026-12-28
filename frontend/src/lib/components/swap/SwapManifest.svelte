<script lang="ts">
	/*
	 * The Manifest: what a swap carries, as one list grouped the way Sift files things (People, Sites,
	 * Collections, Photo Sets, Songs, then the other files). It is written before anything moves and
	 * every step draws it again; only the state column changes. A group folds open to its files: the
	 * sample the session carries first, then a page at a time, asked once per opening and never by
	 * the poll. On a phone a group's files open as a sheet.
	 *
	 * With `choose`, the guest's offer: a tick per group and per file, the after number, and the
	 * rows already here unticked with why. A row kept out stays on the list in the danger colour.
	 */
	import { goto } from '$app/navigation';
	import type { SvelteSet } from 'svelte/reactivity';
	import {
		Avatar,
		Badge,
		Button,
		Checkbox,
		DataRow,
		DataRows,
		FirstFew,
		Modal,
		ShowMore,
		type BadgeState,
		Hint
	} from '$lib/components/common';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { size } from '$lib/library/facts';
	import {
		afterNumber,
		fileFacts,
		filesAndBytes,
		groupContext,
		groupName,
		haveWords,
		heldFileWords,
		inFilingOrder,
		joined,
		kindIcon,
		landedHref,
		leftOutWords,
		oneThing,
		pillOf,
		stateOf
	} from './manifest';
	import { GROUP_PAGE, groupFiles } from './swap';
	import type { Crossing, ManifestFile, ManifestGroup } from './wire';
	import { GREYED } from '$lib/tips/greyed';
	import { sentenceOf } from '$lib/tips/hints';

	interface Props {
		groups: readonly ManifestGroup[];
		/** What the list is, for a screen reader. */
		label: string;
		/** The session, to ask for a group's files past the sample. */
		sessionId?: string;
		/** The guest's answer as it stands: the groups and the files left unticked, and the files
		 *  that only look like one here ticked to come anyway. */
		choose?: {
			skipped: SvelteSet<string>;
			unticked: SvelteSet<string>;
			/* Absent where nothing looks like a file here can be ticked (the DESIGN GALLERY's). */
			ticked?: SvelteSet<string>;
		} | null;
		/** The file crossing now, drawn on its group's row. */
		now?: Crossing | null;
		/** Before Start: only a row kept out has a state to say. */
		weighing?: boolean;
	}

	let { groups, label, sessionId, choose = null, now = null, weighing = false }: Props = $props();

	const rows = $derived(inFilingOrder(groups));
	const single = $derived(choose ? null : oneThing(rows));

	const TONES: Record<ReturnType<typeof pillOf>['tone'], BadgeState> = {
		queued: 'queued',
		running: 'running',
		done: 'done',
		canceled: 'canceled',
		failed: 'failed',
		skipped: 'skipped'
	};

	function ticked(group: ManifestGroup): boolean | null {
		return choose ? !choose.skipped.has(group.key) : null;
	}

	function canTick(group: ManifestGroup): boolean {
		return choose !== null && !group.left_out && group.to_take > 0;
	}

	function tickGroup(group: ManifestGroup, on: boolean): void {
		if (!choose) return;
		if (on) choose.skipped.delete(group.key);
		else choose.skipped.add(group.key);
	}

	function tickFile(file: ManifestFile, on: boolean): void {
		if (!choose) return;
		if (file.held === 'look') {
			if (on) choose.ticked?.add(file.key);
			else choose.ticked?.delete(file.key);
		} else if (on) choose.unticked.delete(file.key);
		else choose.unticked.add(file.key);
	}

	/* A file here already is never ticked; one that only looks like one is unticked until ticked. */
	function fileOn(group: ManifestGroup, file: ManifestFile): boolean {
		if (!choose || file.held === 'same' || choose.skipped.has(group.key)) return false;
		if (file.held === 'look') return choose.ticked?.has(file.key) ?? false;
		return !choose.unticked.has(file.key);
	}

	/* The groups folded open, and the files read for each past its sample. */
	let open = $state<string | null>(null);
	let pages = $state<Record<string, { files: ManifestFile[]; total: number }>>({});
	/* The groups with a page on its way: one group's read does not hold up another's. */
	const reading = new Set<string>();

	function filesOf(group: ManifestGroup): ManifestFile[] {
		return pages[group.key]?.files ?? group.sample;
	}

	function moreOf(group: ManifestGroup): number {
		const page = pages[group.key];
		return page ? page.total - page.files.length : group.more;
	}

	async function readMore(group: ManifestGroup): Promise<void> {
		if (!sessionId || reading.has(group.key)) return;
		reading.add(group.key);
		const have = filesOf(group);
		try {
			const page = await groupFiles(sessionId, group.key, have.length, GROUP_PAGE);
			pages = { ...pages, [group.key]: { files: [...have, ...page.files], total: page.total } };
		} catch {
			// Out of reach for now: the sample stays, and the press asks again.
		} finally {
			reading.delete(group.key);
		}
	}

	/* Each group's files a first few at a time; a step past what is read asks for the next page. A
	   manifest with no session to ask holds only its sample, and says how many more it has. */
	const groupSteps = new Map<string, FirstFew>();

	function stepsOf(group: ManifestGroup): FirstFew {
		let steps = groupSteps.get(group.key);
		if (!steps) {
			const now = () => groups.find((one) => one.key === group.key) ?? group;
			steps = new FirstFew(() => filesOf(now()).length + (sessionId ? moreOf(now()) : 0), {
				held: () => filesOf(now()).length,
				fetch: () => readMore(now())
			});
			groupSteps.set(group.key, steps);
		}
		return steps;
	}

	function toggle(group: ManifestGroup): void {
		open = open === group.key ? null : group.key;
	}

	/* The narrow form is chosen by the room the table has, not only by the window: a drawer on a
	   wide window is as narrow as a phone. Zero is "not measured yet". */
	const TIGHT_UNDER = 576;
	let room = $state(0);
	const tight = $derived(phoneWidth.yes || (room > 0 && room < TIGHT_UNDER));

	/* A number stays on the line of its unit, so a narrow line breaks between two figures. */
	function unbroken(text: string): string {
		return text.replace(/(\d) (?=\p{L})/gu, '$1\u00a0');
	}

	/* A track for Open what landed only while a landed group has a page to open; on a phone the
	   press stands under the name instead, leaving the row its width. */
	const openable = $derived(
		!tight && rows.some((one) => stateOf(one, null) === 'landed' && landedHref(one) !== null)
	);

	const sheetGroup = $derived(
		tight && open ? (rows.find((one) => one.key === open) ?? null) : null
	);

	const COLUMNS = $derived([
		{ id: 'what', width: 'minmax(0, 1fr)' },
		{ id: 'size', width: '11rem', align: 'end' as const },
		...(choose ? [{ id: 'after', width: '8rem', align: 'end' as const }] : []),
		{ id: 'state', width: '9rem', align: 'end' as const }
	]);
	/* An offer's row has a tick and more to say, and the tick is its state: the words take the row. */
	const TIGHT_COLUMNS = $derived([
		{ id: 'what', width: 'minmax(0, 1fr)' },
		...(choose ? [] : [{ id: 'state', width: '7rem', align: 'end' as const }])
	]);
	/** Why a file's box is greyed: the library has it, or its group is left out. */
	function whyNotTaken(group: ManifestGroup, file: ManifestFile): string {
		const has = file.held === 'same' || (file.held === 'look' && !choose?.ticked);
		const words = has ? heldFileWords(file.held) : null;
		if (words) return sentenceOf(words);
		return choose?.skipped.has(group.key) ? GREYED.groupLeftOut : '';
	}
</script>

{#snippet picture(group: ManifestGroup)}
	{#if group.kind === 'person' || group.kind === 'site'}
		<span class="face"><Avatar name={groupName(group)} shape="face" decorative /></span>
	{:else}
		<span class="glyph"><Icon name={kindIcon(group.kind)} size={20} /></span>
	{/if}
{/snippet}

{#snippet pill(group: ManifestGroup)}
	{#if !weighing || group.left_out}
		{@const said = pillOf(stateOf(group, ticked(group)), group)}
		<Badge state={TONES[said.tone]} label={said.word} />
	{/if}
{/snippet}

{#snippet fileTick(group: ManifestGroup, file: ManifestFile)}
	{#if choose}
		<Hint onlyWhy heading={file.title} sentence={whyNotTaken(group, file)}>
			<Checkbox
				state={fileOn(group, file) ? 'on' : 'off'}
				disabled={file.held === 'same' ||
					(file.held === 'look' && !choose.ticked) ||
					choose.skipped.has(group.key)}
				label="Take {file.title}"
				onchange={(next) => tickFile(file, next === 'on')}
			/>
		</Hint>
	{/if}
{/snippet}

<!-- Under its group, on the group's own columns: the title under the name, the facts under the
     size. In the phone's sheet, a plain list. -->
{#snippet fileList(group: ManifestGroup, aligned: boolean)}
	{#if aligned}
		<DataRows
			items={stepsOf(group).of(filesOf(group))}
			key={(file: ManifestFile) => file.key}
			label="The files of {groupName(group)}"
		>
			{#snippet row(file: ManifestFile)}
				{@const held = heldFileWords(file.held)}
				{#snippet title()}
					<span class="file">
						{@render fileTick(group, file)}
						<span class="title">{file.title}</span>
						{#if held}<span class="facts">{held}</span>{/if}
					</span>
				{/snippet}
				{#snippet facts()}
					<span class="facts">{fileFacts(file)}</span>
				{/snippet}
				<DataRow compact indent={1} cells={{ what: title, size: facts }} />
			{/snippet}
		</DataRows>
	{:else}
		<ul class="files" aria-label="The files of {groupName(group)}">
			{#each stepsOf(group).of(filesOf(group)) as file (file.key)}
				{@const held = heldFileWords(file.held)}
				<li>
					<!-- On a phone the whole line is the tick's press. -->
					<svelte:element
						this={choose && phoneWidth.yes ? 'label' : 'span'}
						class="file wraps"
						class:pressed={choose !== null}
					>
						{@render fileTick(group, file)}
						<span class="title">{file.title}</span>
						<span class="facts">{held ?? fileFacts(file)}</span>
					</svelte:element>
				</li>
			{/each}
		</ul>
	{/if}
	<ShowMore of={stepsOf(group)} noun="files" />
	{#if !sessionId && moreOf(group) > 0 && stepsOf(group).shown === filesOf(group).length}
		<p class="note">And {counted(moreOf(group))} more.</p>
	{/if}
{/snippet}

{#if single}
	<div class="single">
		{@render picture(single)}
		<p class="sentence">
			<span class="name">{groupName(single)}</span>{#if groupContext(single)}<span class="context">
					, {groupContext(single)}
				</span>{/if}: {filesAndBytes(single.files, single.bytes)}
		</p>
		{@render pill(single)}
	</div>
	{#if now && now.group === single.key}
		<p class="now">Now: {now.title}, {size(now.size)}</p>
	{/if}
{:else}
	<div class="fit" bind:clientWidth={room}>
		<!-- A list declares its columns once, so the other form is another list. -->
		{#key tight}
			<DataRows
				items={rows}
				key={(group: ManifestGroup) => group.key}
				{label}
				columns={tight ? TIGHT_COLUMNS : COLUMNS}
				actions={openable ? '10rem' : undefined}
				folds
			>
				{#snippet row(group: ManifestGroup)}
					{@const href = stateOf(group, null) === 'landed' ? landedHref(group) : null}
					{#snippet what()}
						<span class="what" class:out={group.left_out !== null}>
							{#if canTick(group)}
								<!-- On a phone the picture is part of the tick's press. -->
								<svelte:element this={phoneWidth.yes ? 'label' : 'span'} class="take">
									<Checkbox
										state={ticked(group) ? 'on' : 'off'}
										label="Take {groupName(group)}"
										onchange={(next) => tickGroup(group, next === 'on')}
									/>
									{@render picture(group)}
								</svelte:element>
							{:else}
								{@render picture(group)}
							{/if}
							<span class="words">
								<span class="name">{groupName(group)}</span>
								{#if group.left_out}
									<span class="context reason">{leftOutWords(group)}</span>
								{:else}
									{#if groupContext(group)}<span class="context">{groupContext(group)}</span>{/if}
									{#if choose && haveWords(group)}<span class="context">
											{haveWords(group)}
										</span>{/if}
									{#if now && now.group === group.key}
										<span class="context now">Now: {now.title}, {size(now.size)}</span>
									{/if}
									{#if group.failed > 0}
										<span class="context reason">{counted(group.failed)} couldn't be imported</span>
									{/if}
								{/if}
								{#if tight && !group.left_out}
									<span class="context">
										{unbroken(
											joined(
												filesAndBytes(group.files, group.bytes),
												choose ? afterNumber(group, ticked(group) === true) : null
											)
										)}
									</span>
									{#if href}
										<span class="open">
											<Button tone="quiet" onclick={() => void goto(href)}>
												Open what you received
											</Button>
										</span>
									{/if}
								{/if}
							</span>
						</span>
					{/snippet}
					{#snippet sized()}
						{#if !group.left_out}<span class="figure">
								{filesAndBytes(group.files, group.bytes)}
							</span>{/if}
					{/snippet}
					{#snippet after()}
						{@const said = afterNumber(group, ticked(group) === true)}
						{#if said && !group.left_out}<span class="figure">{said}</span>{/if}
					{/snippet}
					{#snippet state()}
						{@render pill(group)}
					{/snippet}
					{#snippet landed()}
						{#if href}
							<Button tone="quiet" onclick={() => void goto(href)}>Open what you received</Button>
						{/if}
					{/snippet}
					<DataRow
						cells={{ what, size: sized, after, state }}
						expanded={open === group.key && !tight}
						ontoggle={group.left_out || group.files === 0 ? undefined : () => toggle(group)}
						toggleLabel="the files of {groupName(group)}"
						actions={href && openable ? landed : undefined}
					>
						{#snippet expansion()}
							{#if open === group.key && !tight}
								{@render fileList(group, true)}
							{/if}
						{/snippet}
					</DataRow>
				{/snippet}
			</DataRows>
		{/key}
	</div>
{/if}

{#if sheetGroup}
	<Modal
		open
		title={groupName(sheetGroup)}
		description={filesAndBytes(sheetGroup.files, sheetGroup.bytes)}
		onOpenChange={(next) => {
			if (!next) open = null;
		}}
	>
		{#snippet children()}
			{@render fileList(sheetGroup, false)}
		{/snippet}
	</Modal>
{/if}

<style>
	/* The box whose width picks the form: never widened by what is in it. */
	.fit {
		min-inline-size: 0;
	}

	.single {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.sentence {
		flex: 1;
		min-inline-size: 0;
		margin: 0;
	}

	.what {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-inline-size: 0;
	}

	.take {
		display: flex;
		flex: none;
		align-items: center;
		gap: var(--space-3);
	}

	.words {
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
	}

	.name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.context {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.now {
		margin: 0;
		color: var(--sift-ink-2);
		overflow-wrap: anywhere;
	}

	/* Kept out: the danger colour on the name and the reason, as a refused pick wears it. */
	.out .name,
	.reason {
		color: var(--sift-bad-text);
	}

	/* The picture's box: a disc the row's control height, the size the Avatar fills. */
	.face {
		display: block;
		inline-size: var(--control-height);
		flex: none;
		border-radius: var(--radius-full);
		overflow: hidden;
	}

	.open {
		display: flex;
	}

	.glyph {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		inline-size: var(--control-height);
		block-size: var(--control-height);
		flex: none;
		color: var(--sift-ink-2);
	}

	.figure {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.files {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.file {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	/* In the sheet: the title and its facts on one line where there is room, the facts under it
	   where there is not. */
	.file.wraps {
		flex-wrap: wrap;
		row-gap: 0;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.take,
		.file.pressed {
			min-block-size: var(--touch-target);
		}
	}

	.wraps .facts {
		margin-inline-start: auto;
	}

	.wraps .title {
		flex-basis: var(--card-column-min);
	}

	.title {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.facts,
	.note {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		font-variant-numeric: tabular-nums;
	}
</style>
