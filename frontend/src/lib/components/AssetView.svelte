<script lang="ts">
	import { bridge } from '$lib/bridge';
	import { abLoop } from '$lib/player/loop.svelte';
	import { onMount, untrack } from 'svelte';
	import { offerViewer } from '$lib/remote/offer.svelte';
	import { judge, tally } from '$lib/library/judgement.svelte';
	import { api, ApiError, isMissing } from '$lib/api/client';
	import AssetDetailControls from '$lib/components/AssetDetailControls.svelte';
	import AssetNamed from '$lib/components/AssetNamed.svelte';
	import { thumbUrl } from '$lib/entity/art';
	import { runNowVerb, type Verb } from '$lib/grid/verbs';
	import { loadRunNowGroups, runNow, runNowGroups } from '$lib/jobs/run-now.svelte';
	import FileActions from '$lib/components/FileActions.svelte';
	import FileMore from '$lib/components/FileMore.svelte';
	import { askOrganize, type OrganizeAsk } from '$lib/organize/copies';
	import FileRecordPanel from '$lib/components/FileRecordPanel.svelte';
	import FileBandRows from '$lib/components/FileBandRows.svelte';
	import { FileBand, PANEL_WAIT_MS } from '$lib/components/file-band.svelte';
	import { FileHistory } from '$lib/components/file-history.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Drawer from '$lib/components/common/Drawer.svelte';
	import FileVerbs from '$lib/components/common/FileVerbs.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import SplitButton from '$lib/components/common/SplitButton.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import HiddenFileStage from '$lib/components/player/HiddenFileStage.svelte';
	import StageNotice from '$lib/components/player/StageNotice.svelte';
	import { noticeLabel, noticeWords } from '$lib/player/facts';
	import type { PlaybackPlan } from '$lib/player/playback';
	import { newSitting } from '$lib/player/sitting.svelte';
	import { bellsRung, neighboursOf, panelPlace, takeRecord } from '$lib/player/asset-view';
	import MediaStage from '$lib/components/player/MediaStage.svelte';
	import StageMenu from '$lib/components/player/StageMenu.svelte';
	import { swipeBetween, type SwipeWay } from '$lib/components/player/swipe';
	import { Pages } from '$lib/components/player/pages.svelte';
	import PagesBeside from '$lib/components/player/PagesBeside.svelte';
	import { run } from '$lib/player/run.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { finger } from '$lib/components/player/finger.svelte';
	import Player from '$lib/components/player/Player.svelte';
	import StillView from '$lib/components/player/StillView.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { fields, SaveRefused } from '$lib/entity/records.svelte';
	import FacesInThis from '$lib/components/FacesInThis.svelte';
	import LooksLikeThis from '$lib/components/LooksLikeThis.svelte';
	import SameMusic from '$lib/components/SameMusic.svelte';
	import {
		HISTORY_SETTLE_MS,
		jobChanges,
		libraryChanges,
		rereadOnHistoryChange,
		WalkingPace,
		whenChanged
	} from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { saveToDevice } from '$lib/capture/copy-out';
	import type { components } from '$lib/api/schema';
	import { matches, stepAsked } from '$lib/shell/shortcuts';
	import { reveal } from '$lib/shell/motion.svelte';
	import {
		popoutExpanded,
		recallInterfaceState,
		rememberPopoutExpanded
	} from '$lib/shell/interface-state.svelte';

	let plan = $state<PlaybackPlan | null>(null);

	export type AssetDetail = components['schemas']['AssetDetail'];

	interface Props {
		id: string;
		onloaded?: (asset: AssetDetail) => void;
		onnext?: () => void;
		onprevious?: () => void;
		oncarried?: (way: SwipeWay) => Promise<boolean>;
		onpulled?: (x: number) => void;
		onclose?: () => void;
		onplayedthrough?: () => void;
		reachedByRun?: boolean;
		onstarted?: () => void;
		onopen?: (id: string, runs: boolean) => void;
		ongone?: (id: string) => void;
		startAt?: number | null;
		playUntil?: number | null;
	}

	let {
		id,
		onloaded,
		onnext,
		onprevious,
		oncarried,
		onpulled,
		onclose,
		onplayedthrough,
		reachedByRun = false,
		onstarted,
		onopen,
		ongone,
		startAt = null,
		playUntil = null
	}: Props = $props();

	let seekTo = $state<{ ms: number } | null>(null);
	$effect(() => {
		void id;
		seekTo = startAt === null ? null : { ms: startAt };
	});

	$effect(() => {
		const from = startAt;
		const to = playUntil;
		const clip = id;
		untrack(() => {
			if (from === null || to === null) {
				if (abLoop.owns(clip)) abLoop.clear();
				return;
			}
			abLoop.arm(clip, from / 1000, to / 1000);
		});
	});

	function onKeydown(event: KeyboardEvent) {
		if (matches(event, 'player.save')) {
			if (!asset) return;
			event.preventDefault();
			void saveToDevice(asset);
			return;
		}
		const clip = asset?.media_type === 'video' && !asset.concealed;
		const asked = stepAsked(event, { clip, clipSteps: stepButtons });
		if (asked === null) return;
		const go = asked === 'next' ? onnext : onprevious;
		if (!go) return;
		event.preventDefault();
		go();
	}

	let asset = $state<AssetDetail | null>(null);

	const shownId = $derived(asset === null ? '' : asset.id);

	let shownClip = $state<ReturnType<typeof Player> | null>(null);
	let shownStill = $state<ReturnType<typeof StillView> | null>(null);
	const offeredMarks = judge(() => ({
		id: asset?.id ?? '',
		favorite: asset?.favorite ?? false,
		rating: asset?.rating ?? null
	}));
	const offeredCount = tally(() => ({ id: asset?.id ?? '', o_count: asset?.o_count ?? 0 }));
	onMount(() =>
		offerViewer(
			() => (asset?.media_type === 'video' ? shownClip?.remote() : shownStill?.remote()) ?? null,
			() =>
				asset === null || asset.concealed
					? {}
					: {
							'player.favorite': ({ key, value }) => {
								if (key !== null) return false;
								offeredMarks.setFavorite(value === null ? !offeredMarks.favorite : value === 1);
								return true;
							},
							'player.count': ({ key }) => {
								if (key !== null) return false;
								offeredCount.more();
								return true;
							}
						},
			() =>
				asset === null || asset.concealed
					? {}
					: { favorite: offeredMarks.favorite, count: offeredCount.count }
		)
	);

	const band = new FileBand(() => id);

	let failed = $state(false);
	let organizing = $state.raw<OrganizeAsk | null>(null);

	const label = $derived(asset ? (asset.filename ?? asset.original_filename ?? null) : null);

	const viewId = $props.id();
	const RECORD_FORM = `record-${viewId}`;

	let editingRecord = $state(false);

	let addingField = $state<string | null>(null);

	const RECORD_TABS = ['about', 'media', 'history'] as const;
	type RecordTab = (typeof RECORD_TABS)[number];

	let recordTab = $state<RecordTab>(RECORD_TABS[0]);

	function showPane(next: RecordTab) {
		recordTab = next;
		if (next === 'history') void thread.load(id, () => id);
	}

	function choosePane(next: string) {
		showPane(next as RecordTab);
	}

	const thread = new FileHistory();
	rereadOnHistoryChange(() => thread.soon(() => id), 0);

	function editRecord(field: string | null = null) {
		addingField = field;
		showPane('about');
		editingRecord = true;
	}

	function closeRecordForm() {
		editingRecord = false;
		addingField = null;
	}

	const recordValues = $derived.by(() => {
		const file = asset;
		if (!file) return {};

		const held = file as unknown as Record<string, unknown>;
		const out: Record<string, unknown> = {
			dimensions: file.width && file.height ? [file.width, file.height] : null
		};
		for (const one of fields.of('asset')) {
			if (one.key === 'dimensions') continue;
			out[one.key] = held[one.key] ?? null;
		}
		return out;
	});

	function written(value: unknown): string | null {
		const text = typeof value === 'string' ? value.trim() : '';
		return text === '' ? null : text;
	}

	async function saveRecord(draft: Record<string, unknown>) {
		const file = asset;
		if (!file) return;

		const body: Record<string, unknown> = {};
		for (const one of fields.drawn('asset')) {
			if (!one.editable || one.key === 'filename') continue;
			if (!(one.key in draft)) continue;
			body[one.key] =
				one.kind === 'links' || one.kind === 'names'
					? ((draft[one.key] as unknown[]) ?? [])
					: written(draft[one.key]);
		}
		await api.put(`/assets/${file.id}`, { body });

		const wanted = String(draft.filename ?? '').trim();
		if (wanted && wanted !== (file.filename ?? '')) {
			try {
				await api.post(`/assets/${file.id}/rename`, { body: { name: wanted } });
			} catch (failure) {
				await load();
				throw new SaveRefused(
					failure instanceof ApiError && failure.detail
						? failure.detail
						: "Sift couldn't rename this file."
				);
			}
		}

		editingRecord = false;
		await load();
	}

	let expanded = $state(popoutExpanded());
	onMount(() => {
		void recallInterfaceState().then(() => {
			expanded = popoutExpanded();
		});
	});

	const FOLD = `fold-${viewId}`;

	function toggleFold() {
		expanded = !expanded;
		rememberPopoutExpanded(expanded);
	}

	const beside = $derived.by(() => {
		void run.relisted;
		return run.shuffle ? { previous: null, next: null } : neighboursOf(id);
	});
	const pages = new Pages({
		id: () => id,
		beside: () => beside,
		step: (way) => (way === 'next' ? onnext : onprevious),
		carried: () => oncarried,
		pulled: (x) => onpulled?.(x),
		close: () => onclose?.(),
		info: () => (asset?.concealed ? undefined : openDetails)
	});
	onMount(() => () => pages.stop());

	const underCover = $derived(pages.covers(id, shownId));

	function pictured(): void {
		band.pictured();
		if (underCover) pages.uncover();
	}

	$effect(() => {
		if (!underCover) return;
		const waited = setTimeout(() => pages.uncover(), PANEL_WAIT_MS);
		return () => clearTimeout(waited);
	});

	const stepButtons = $derived(!(phoneWidth.yes && finger.yes));
	let detailsOpen = $state(false);
	let detailsDrawn = $state(false);

	function openDetails() {
		detailsDrawn = true;
		detailsOpen = true;
	}

	$effect(() => {
		void id;
		untrack(() => {
			if (!detailsOpen) detailsDrawn = false;
		});
	});

	$effect(() => {
		if (session.isAdmin) loadRunNowGroups();
	});
	const running = $derived(runNowVerb(runNowGroups(), (ids, run) => void runNow(ids, run)));

	function ownVerbs(
		file: { media_type: string },
		canOrganize: boolean,
		rename: () => void,
		undo: (() => void) | null,
		undoLabel: string
	): Verb[] {
		const verbs: Verb[] = [];
		if (canOrganize) {
			verbs.push({
				id: 'rename',
				label: 'Rename',
				icon: 'edit_square',
				group: 'change',
				run: rename
			});
		}
		if (undo) {
			verbs.push({
				id: 'undo-move',
				label: undoLabel,
				icon: 'settings_backup_restore',
				group: 'change',
				run: undo
			});
		}
		if (!session.isAdmin) return verbs;
		if (running) verbs.push(running);
		return verbs;
	}

	const selection = new Selection();
	const surroundings = {
		selection,
		refresh: () => void load(),
		forget: (gone: string) => {
			if (gone === asset?.id) ongone?.(gone);
		}
	};

	$effect(() => {
		void id;
		untrack(() => void load());
	});

	let following: ReturnType<typeof setTimeout> | undefined;

	function followNow() {
		clearTimeout(following);
		if (bellsRung() !== askedAt) void rereadRecord();
	}
	function followSoon() {
		clearTimeout(following);
		following = setTimeout(followNow, HISTORY_SETTLE_MS);
	}
	const bells = new WalkingPace(() => (void band.load(id), thread.soon(() => id), followSoon()));
	whenChanged(libraryChanges, bells);
	whenChanged(jobChanges, bells);
	$effect(() => () => {
		clearTimeout(following);
		thread.stop();
		band.stop();
	});

	let askedAt = -1;
	async function rereadRecord() {
		const wanted = id;
		if (asset === null || asset.id !== wanted) return;
		askedAt = bellsRung();
		try {
			const loaded = await api.get<AssetDetail>(`/assets/${wanted}`);
			if (wanted !== id || asset === null || asset.id !== wanted) return;
			if (JSON.stringify(loaded) === JSON.stringify(asset)) return;
			asset = loaded;
			onloaded?.(loaded);
		} catch (error) {
			if (isMissing(error) && wanted === id) failed = true;
		}
	}

	const sitting = newSitting();

	const place = $derived(panelPlace(id));

	onMount(() => {
		const onLeave = () => sitting.end();
		window.addEventListener('pagehide', onLeave);
		return () => {
			window.removeEventListener('pagehide', onLeave);
			sitting.end();
		};
	});

	async function load() {
		const wanted = id;
		failed = false;
		thread.reset();
		if (recordTab === 'history') void thread.load(id, () => id);
		const held = takeRecord(wanted);
		if (organizing?.id !== wanted) organizing = askOrganize(wanted);
		askedAt = bellsRung();
		band.step(() => {
			void thread.load(wanted, () => id);
			if (held?.stale) void rereadRecord();
		});
		try {
			const loaded = held?.record ?? (await api.get<AssetDetail>(`/assets/${wanted}`));
			if (wanted !== id) return;
			asset = loaded;
			onloaded?.(loaded);
			if (loaded.concealed) pictured();
			if (loaded.media_type !== 'video') sitting.start(wanted, panelPlace(wanted));
		} catch {
			if (wanted !== id) return;
			failed = true;
			pictured();
		}
	}
</script>

<svelte:window onkeydown={onKeydown} />

{#if failed}
	<p class="note">Sift couldn't find this file, or you don't have access to it.</p>
{:else if !asset}
	<p class="note">Loading&hellip;</p>
{:else}
	{@const file = asset}
	{#snippet stageNotice()}
		<StageNotice label={noticeLabel(plan, asset?.playback_repair)}>
			{noticeWords(plan, asset?.playback_repair)}
			{#if asset?.playback_repair === 'off' && (!plan || plan.route === 'direct')}
				<SettingLink section="performance" setting="performance.repair_playback">
					Open the setting
				</SettingLink>
			{/if}
		</StageNotice>
	{/snippet}

	<div
		class="swipe"
		class:fills={phoneWidth.yes}
		style:--carry={pages.carry}
		style:--carry-glide={pages.glide}
		onerrorcapture={(event) => {
			if (!(event.target as Element).closest('.pages')) pictured();
		}}
		{@attach swipeBetween(() => pages.targets(shownStill?.isMagnified() ?? false))}
	>
		<StageMenu
			{file}
			label={label ?? 'This file'}
			organizing={organizing ?? undefined}
			around={surroundings}
		>
			<MediaStage
				notice={!asset.concealed && noticeWords(plan, asset.playback_repair)
					? stageNotice
					: undefined}
				asset={asset.concealed ? undefined : { id: asset.id, filename: label ?? asset.id }}
			>
				{#snippet media()}
					{#if !asset}
						<span></span>
					{:else if asset.concealed}
						<HiddenFileStage {onnext} {onprevious} />
					{:else if asset.media_type === 'video'}
						<Player
							bind:this={shownClip}
							id={shownId}
							onprevious={stepButtons ? onprevious : undefined}
							onnext={stepButtons ? onnext : undefined}
							draggable={bridge.canNativeDrag()}
							poster={thumbUrl(asset)}
							sprite={asset.sprite}
							art={asset.art}
							favorite={asset.favorite}
							rating={asset.rating}
							file={{
								width: asset.width,
								height: asset.height,
								container: asset.container,
								size_bytes: asset.size_bytes,
								vcodec: asset.vcodec,
								acodec: asset.acodec,
								fps: asset.fps,
								bit_depth: asset.bit_depth
							}}
							{onopen}
							{onplayedthrough}
							onstarted={() => (pictured(), onstarted?.())}
							onnoframe={(without) => without && pictured()}
							{seekTo}
							{place}
							onplan={(next) => (plan = next)}
						/>
					{:else}
						<StillView
							bind:this={shownStill}
							id={shownId}
							mediaType={asset.media_type}
							onprevious={stepButtons ? onprevious : undefined}
							onnext={stepButtons ? onnext : undefined}
							durationMs={asset.duration_ms}
							file={asset}
							mayNotDraw={asset.browser_may_not_draw}
							onpicturesize={pictured}
							{onopen}
							{onplayedthrough}
							{reachedByRun}
						/>
					{/if}
					{#if phoneWidth.yes}
						<PagesBeside {pages} up={band.settled === id} />
					{/if}
				{/snippet}
			</MediaStage>
		</StageMenu>
	</div>

	{#if !asset.concealed}
		<FileVerbs items={[file]} organizing={organizing ?? undefined} around={surroundings}>
			{#snippet children(verbs)}
				{@const on = [file.id]}
				{@const save = verbs.named('save', on, file.id)}
				{@const share = verbs.named('share', on, file.id)}
				{@const hide = verbs.named('hide', on, file.id)}
				{@const move = verbs.named('move', on, file.id)}
				{@const all = verbs.menu(on, file.id)}
				{@const addTo = all.find((one) => one.id === 'add')}
				{@const places = addTo?.children ?? []}
				{@const loose = all.find((one) => one.id === 'tag')}
				{@const puttable = [
					...places,
					...(loose && !places.some((one) => one.id === loose.id) ? [loose] : [])
				]}
				{@const listed = [save, share, hide, move].filter((one) => one !== undefined)}
				{@const changing = all.filter((one) => ['edit', 'gif', 'compress'].includes(one.id))}
				{@const enriching = all.filter((one) => one.group === 'enrich')}
				{@const destroys = [verbs.named('delete', on, file.id)].filter((one) => one !== undefined)}
				<div class="acts" class:fills={phoneWidth.yes}>
					{#if !phoneWidth.yes}
						<AssetNamed {file} {label} onshare={share ? () => share.run?.(on) : undefined} />
						<Button
							tone="ghost"
							icon={expanded ? 'expand_less' : 'expand_more'}
							aria-expanded={expanded}
							aria-controls={FOLD}
							onclick={toggleFold}
						>
							{expanded ? 'Collapse' : 'Expand'}
						</Button>
					{/if}
					<div class="ends">
						<AssetDetailControls
							id={shownId}
							favorite={file.favorite}
							rating={file.rating}
							oCount={file.o_count}
						/>
						<FileActions
							id={shownId}
							filename={label}
							first={organizing}
							onrenamed={() => void load()}
						>
							{#snippet children({ canOrganize, rename, undo, undoLabel })}
								{#if phoneWidth.yes}
									{#if share}
										<Button
											tone="ghost"
											icon={share.icon}
											iconSize={20}
											onclick={() => share.run?.(on)}
										>
											{share.label}
										</Button>
									{/if}
									<MenuButton label="Add this file to">
										{#snippet trigger({ props })}
											<Button {...props} tone="ghost" icon="add" iconSize={20}>Add to</Button>
										{/snippet}
										<VerbMenuItems verbs={puttable} ids={on} subjectId={file.id} />
									</MenuButton>
									<Button
										tone="ghost"
										icon="info"
										iconSize={20}
										aria-label="Show info"
										aria-expanded={detailsOpen}
										onclick={openDetails}
									>
										Info
									</Button>
									<FileMore
										verbs={[
											...listed,
											...enriching,
											...changing,
											...ownVerbs(file, canOrganize, rename, undo, undoLabel),
											...destroys
										]}
										id={file.id}
									/>
								{:else}
									<SplitButton
										icon="add"
										trailingIcon="more_vert"
										trailingLabel="Options for this file"
										leadMenuLabel="Add this file to"
									>
										Add to
										{#snippet leadMenu()}
											<VerbMenuItems verbs={puttable} ids={on} subjectId={file.id} />
										{/snippet}
										{#snippet menu()}
											<VerbMenuItems
												verbs={[
													...listed,
													...enriching,
													...changing,
													...ownVerbs(file, canOrganize, rename, undo, undoLabel),
													...destroys
												]}
												ids={on}
												subjectId={file.id}
											/>
										{/snippet}
									</SplitButton>
								{/if}
							{/snippet}
						</FileActions>
					</div>
				</div>

				{#snippet sections()}
					<div class="under">
						{#if band.settled}
							<FileBandRows
								{band}
								fileId={band.settled}
								name={band.settled === id ? label : null}
							/>
							<FacesInThis
								id={band.settled}
								seekable={file.media_type === 'video'}
								onseek={(moment) => (seekTo = moment)}
							/>
							<LooksLikeThis id={band.settled} cannotCompare={file.fingerprint_verdict ?? null} />
							<SameMusic id={band.settled} name={file.title ?? label} />
						{/if}
						<FileRecordPanel
							{file}
							shownId={band.settled || shownId}
							onlySite={band.onlySite}
							bind:tab={recordTab}
							editing={editingRecord}
							adding={addingField}
							formId={RECORD_FORM}
							values={recordValues}
							{thread}
							current={() => id}
							onchoose={choosePane}
							onedit={(field) => editRecord(field)}
							onclose={closeRecordForm}
							onsave={saveRecord}
							onreload={load}
						/>
					</div>
				{/snippet}
				{#if expanded && !phoneWidth.yes}
					<div class="fold" id={FOLD} transition:reveal>
						{@render sections()}
					</div>
				{/if}
				{#if phoneWidth.yes}
					<Drawer side="bottom" label="Info" bind:open={detailsOpen}>
						{#if detailsDrawn}
							{@render sections()}
						{/if}
					</Drawer>
				{/if}
			{/snippet}
		</FileVerbs>
	{/if}
{/if}

<style>
	.acts {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-2);
		margin-block-start: var(--space-3);
	}

	.ends {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		flex: 1 1 0;
		justify-content: flex-end;
	}

	.swipe {
		display: contents;
	}

	.swipe.fills {
		display: block;
		touch-action: none;
	}

	.swipe.fills :global(.stage > :is(video, img, canvas, .gone, .over, .concealed)) {
		transform: var(--carry, none);
		transition: var(--carry-glide, none);
	}

	.swipe.fills :global(.player-bar button:not(.marker)) {
		min-inline-size: var(--touch-target);
		min-block-size: var(--touch-target);
	}

	.acts.fills {
		container-type: inline-size;
		flex-wrap: nowrap;
		block-size: var(--topbar-height);
		margin-block-start: 0;
	}

	.acts.fills .ends {
		display: grid;
		grid-auto-flow: column;
		grid-auto-columns: minmax(auto, 1fr);
		gap: 0;
	}

	.acts.fills .ends > :global(.detail-controls) {
		display: contents;
	}

	.acts.fills :global(button) {
		min-inline-size: min(var(--touch-target), calc(100cqi / 7));
		min-block-size: var(--touch-target);
		inline-size: 100%;
		display: inline-flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: var(--space-1);
		padding-inline: 0;
		font: var(--text-label);
	}

	.acts.fills :global(button::after) {
		inset-inline: 0;
	}

	@container (max-width: 350px) {
		.acts.fills :global(:is(.words, .btn:not(.mark-press) > .label)) {
			position: absolute;
			clip-path: inset(50%);
		}
	}

	.fold {
		display: flex;
		flex-direction: column;
	}

	.under {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		margin-block-start: var(--space-4);
	}

	.note {
		margin: 0;
		padding: var(--space-8);
		text-align: center;
		font: var(--text-body);
		color: var(--sift-ink-3);
	}
</style>
