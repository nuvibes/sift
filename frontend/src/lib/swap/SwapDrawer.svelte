<script lang="ts">
	/* NOT ON THE GALLERY: it starts a real swap. */
	import { afterNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import ChipRow from '$lib/components/common/ChipRow.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Drawer from '$lib/components/common/Drawer.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Tabs from '$lib/components/common/Tabs.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { FirstFewEach } from '$lib/components/common/show-more.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import EntityPreview, { entityPicture } from '$lib/components/EntityPreview.svelte';
	import JoinSwap from '$lib/components/swap/JoinSwap.svelte';
	import SwapLaunch from '$lib/components/swap/SwapLaunch.svelte';
	import { pageOf, type EntityKind } from '$lib/entity/related.svelte';
	import type { SwapStarted } from '$lib/components/swap/swap';
	import type { IconName } from '$lib/design/icons';
	import { strokes } from '$lib/components/player/swipe';
	import { counted } from '$lib/entity/entity-counts';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import { standsAtTheFoot } from '$lib/shell/foot-stack';
	import { keyboard } from '$lib/shell/keyboard.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { askNames, nameNow } from '$lib/entity/names-now.svelte';
	import { tick, untrack } from 'svelte';
	import { guide } from '$lib/tips/guide.svelte';
	import { standsAside } from '$lib/tips/tours';
	import { session } from '$lib/shell/session.svelte';
	import { swapAsk } from './ask.svelte';
	import { swapMode, type SwapKind } from './mode.svelte';
	import { REQUEST_WORDS } from './requests';
	import { keepExchangePicks } from './exchange';

	const KINDS: readonly { kind: SwapKind; heading: string; icon: IconName }[] = [
		{ kind: 'person', heading: 'People', icon: 'person' },
		{ kind: 'site', heading: 'Sites', icon: 'public' },
		{ kind: 'tag', heading: 'Tags', icon: 'shoppingmode' },
		{ kind: 'collection', heading: 'Collections', icon: 'box' },
		{ kind: 'photo_set', heading: 'Photo Sets', icon: 'photo_library' },
		{ kind: 'song', heading: 'Music', icon: 'music_note_2' },
		{ kind: 'folder', heading: 'Folders', icon: 'folder' },
		{ kind: 'asset', heading: 'Files', icon: 'article' }
	];

	type SwappedEntity = Extract<EntityKind, SwapKind>;

	const ENTITIES: ReadonlySet<string> = new Set<SwappedEntity>([
		'person',
		'site',
		'tag',
		'collection',
		'photo_set',
		'song'
	]);

	function entityOf(kind: SwapKind): SwappedEntity | null {
		return ENTITIES.has(kind) ? (kind as SwappedEntity) : null;
	}

	function askForNames(): void {
		for (const kind of ENTITIES) {
			const ids = swapMode.picks.filter((pick) => pick.kind === kind).map((pick) => pick.id);
			if (ids.length > 0) void askNames(kind as SwappedEntity, ids);
		}
	}
	$effect(() => {
		if (swapMode.picks.length === 0) return;
		untrack(askForNames);
	});
	reloadOnLibraryChange(askForNames);

	function calledNow(kind: SwappedEntity, pick: { id: string; name: string }): string {
		return nameNow(kind, pick.id) ?? pick.name;
	}

	const chipSteps = new FirstFewEach();

	const groups = $derived(
		KINDS.map((one) => {
			const picks = swapMode.picks.filter((pick) => pick.kind === one.kind);
			const steps = chipSteps.of(one.kind, () => picks.length);
			return { ...one, picks, steps, shown: picks.slice(0, steps.shown) };
		}).filter((one) => one.picks.length > 0)
	);

	const asks = $derived(session.viewer?.role === 'guest');
	$effect(() => {
		if (swapMode.on && asks && !phoneWidth.yes) swapMode.leave();
	});

	function ask(): void {
		fold();
		swapAsk.picks(swapMode.picks, () => swapMode.leave());
	}

	function started(begun: SwapStarted): void {
		swapMode.leave();
		void goto(`/swap?${new URLSearchParams({ session: begun.session_id })}`);
	}

	const DIRECTIONS = [
		{ id: 'send', label: 'Send' },
		{ id: 'receive', label: 'Receive' },
		{ id: 'both', label: 'Exchange' }
	];
	let direction = $state('send');
	const picked = $derived(swapMode.chosen());
	let pasting = $state(false);
	let asking = $state(false);

	let entered = $state(false);
	let leaving = $state(false);
	$effect(() => {
		if (swapMode.on) entered = true;
		else leaving = false;
	});

	const up = $derived(swapMode.on && (!phoneWidth.yes || swapMode.reviewing));
	const picks = $derived(
		swapMode.picks.length > 0 ? `${counted(swapMode.picks.length)} selected` : 'Nothing selected'
	);

	function fold(): void {
		swapMode.reviewing = false;
	}

	const covered = $derived(standsAside(page.state));
	afterNavigate(({ type }) => {
		if (type !== 'goto') fold();
	});
	$effect(() => {
		if (covered) fold();
	});

	closesOnBack({ open: () => swapMode.on && !covered, close: () => (leaving = true) });

	$effect(() => {
		if (up && !asks) void tick().then(() => guide.offer('tour.first_swap'));
	});

	function joined(sessionId: string): void {
		swapMode.leave();
		void goto(`/swap?${new URLSearchParams({ session: sessionId })}`);
	}

	function joinedExchange(sessionId: string): void {
		keepExchangePicks(
			sessionId,
			swapMode.picks.map(({ kind, id, name }) => ({ kind, id, name }))
		);
		swapMode.leave();
		void goto(`/swap?${new URLSearchParams({ session: sessionId, exchange: '1' })}`);
	}
</script>

<div class="swap-drawer">
	{#if phoneWidth.yes && swapMode.on && !keyboard.up}
		<div class="folded" role="region" aria-label="Swap" {@attach standsAtTheFoot('swap')}>
			<span class="handle" aria-hidden="true"></span>
			<!-- svelte-ignore a11y_no_static_element_interactions: the bar hands a press or a stroke up
			     anywhere on it to Review, which is the keyboard's way in. -->
			<!-- svelte-ignore a11y_click_events_have_key_events -->
			<div
				class="pull"
				onclick={() => swapMode.review()}
				{@attach strokes(() => ({ live: true, on: { up: () => swapMode.review() } }))}
			>
				<Button tone="ghost" full aria-expanded={swapMode.reviewing}>
					<span aria-live="polite">{picks}</span> &middot; Review
				</Button>
			</div>
			<Tooltip label="Close">
				<Button tone="ghost" icon="close" aria-label="Close" onclick={() => (leaving = true)} />
			</Tooltip>
		</div>
	{/if}

	<Drawer
		open={up}
		label="Swap"
		beside={!phoneWidth.yes}
		side={phoneWidth.yes ? 'bottom' : 'right'}
		onclose={fold}
	>
		<div class="groups">
			{#if swapMode.picks.length === 0}
				<p class="lede">
					Choose files, People, Sites, Tags, Collections, Photo Sets or Songs to add them to the
					Swap.
				</p>
			{:else}
				{#each groups as group (group.kind)}
					<section>
						<SectionHeading>{group.heading}</SectionHeading>
						<ChipRow>
							{#each group.shown as pick (pick.id)}
								{@const kind = entityOf(pick.kind)}
								{#if kind === null}
									<span class="hovered">
										<Chip
											tone="quiet"
											icon={group.icon}
											href={pick.kind === 'asset' ? `/asset/${pick.id}` : undefined}
											onremove={() => swapMode.drop(pick.kind, pick.id)}
											removeLabel="Remove {pick.name}"
										>
											{pick.name}
										</Chip>
									</span>
								{:else}
									{@const called = calledNow(kind, pick)}
									<EntityPreview {kind} id={pick.id} name={called}>
										{#snippet children({ props })}
											<span {...props} class="hovered">
												<Chip
													tone="quiet"
													href={pageOf(kind, pick.id)}
													picture={entityPicture(kind, pick.id, called)}
													onremove={() => swapMode.drop(kind, pick.id)}
													removeLabel="Remove {called}"
												>
													{called}
												</Chip>
											</span>
										{/snippet}
									</EntityPreview>
								{/if}
							{/each}
						</ChipRow>
						<ShowMore of={group.steps} />
					</section>
				{/each}
			{/if}

			{#if asks}
				{#if swapMode.picks.length > 0}
					<Button tone="primary" full onclick={ask}>{REQUEST_WORDS.act}</Button>
				{/if}
			{:else if entered}
				<section>
					<SectionHeading>
						{direction === 'both' ? 'Start the exchange' : 'Start the Swap'}
					</SectionHeading>
					<Tabs
						look="segmented"
						size="panel"
						tabs={DIRECTIONS}
						bind:value={direction}
						label="Send or receive"
					>
						{#snippet pane(which)}
							{#if which !== direction}

							{:else if which === 'receive' && asking}
								<p class="lede">
									Send the token to the other person. They choose what to offer, and you choose what
									to receive.
								</p>
								<SwapLaunch chosen={[]} onstarted={started} way="receive" />
								<div class="instead">
									<Button tone="quiet" onclick={() => (asking = false)}>Join a Swap instead</Button>
								</div>
							{:else if which === 'receive'}
								<JoinSwap framed={false} onjoined={joined} />
								<div class="instead">
									<Button tone="quiet" onclick={() => (asking = true)}>
										Start the Swap instead
									</Button>
								</div>
							{:else if which === 'both' && pasting}
								<p class="lede">
									Paste the token the other person sent you. After you both confirm the code, Sift
									offers what you chose.
								</p>
								<JoinSwap framed={false} exchange onjoined={joinedExchange} />
								<div class="instead">
									<Button tone="quiet" onclick={() => (pasting = false)}>
										Start the exchange instead
									</Button>
								</div>
							{:else}
								<SwapLaunch
									chosen={picked}
									onstarted={started}
									way={which === 'both' ? 'exchange' : 'send'}
								/>
								{#if which === 'both'}
									<div class="instead">
										<Button tone="quiet" onclick={() => (pasting = true)}>
											Join an exchange instead
										</Button>
									</div>
								{/if}
							{/if}
						{/snippet}
					</Tabs>
				</section>
			{/if}
		</div>

		{#snippet footer()}
			<Button tone="quiet" onclick={() => swapMode.leave()}>
				Deselect all and leave swap mode
			</Button>
		{/snippet}
	</Drawer>

	<ConfirmDialog
		bind:open={leaving}
		title="Leave swap mode?"
		consequence="This deselects everything you chose."
		confirmLabel="Deselect all and leave"
		cancelLabel="Keep picking"
		destructive={false}
		onconfirm={() => swapMode.leave()}
	/>
</div>

<style>
	.swap-drawer {
		display: contents;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.swap-drawer {
			--drawer-height: calc(100% - var(--safe-top) - var(--space-10));
		}
	}

	.folded {
		grid-area: swap;
		position: relative;
		display: flex;
		align-items: center;
		gap: var(--space-1);
		min-inline-size: 0;
		padding-block-start: var(--space-2);
		padding-inline: var(--space-2);
		border-block-start: 1px solid var(--sift-line);
		background: var(--sift-surface-1);
	}

	.pull {
		flex: 1;
		min-inline-size: 0;
		cursor: pointer;
		touch-action: none;
	}

	.pull > :global(.btn) {
		pointer-events: none;
	}

	.handle {
		position: absolute;
		inset-block-start: var(--space-1);
		inset-inline: 0;
		margin-inline: auto;
		inline-size: var(--space-8);
		block-size: var(--space-1);
		border-radius: var(--radius-full);
		background: var(--sift-ink-3);
	}

	.groups {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
	}

	.groups section {
		display: flex;
		flex-direction: column;
	}

	.hovered {
		display: flex;
		max-inline-size: 16ch;
	}

	.lede {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.instead {
		display: flex;
		justify-content: flex-end;
		margin-block-start: var(--space-3);
	}
</style>
