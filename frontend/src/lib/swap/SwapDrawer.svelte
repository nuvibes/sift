<script lang="ts">
	/* NOT ON THE GALLERY: it starts a real swap. The gallery draws the `Drawer` it stands in, with
	   picks in it (`drawer`). */
	/*
	 * Swap mode's drawer: what has been picked, and the press that starts the swap from it.
	 *
	 * Beside the page rather than over it (`Drawer`'s `beside`), because the page is where the
	 * picking happens: every press on a tile or a card while the mode is on adds to this list or
	 * takes out of it. It is open exactly while the mode is on, and the mode is left from here or
	 * from the same control in the Add button's panel that entered it.
	 *
	 * The picks are grouped by kind, in the order the Start a swap screen lists its pickers, and
	 * each can be taken out here as well as by pressing it again on the wall.
	 *
	 * Each pick is drawn as the chip the player's Enrichment rows draw for the same thing: the
	 * entity's own picture, a link to its page, and the card that opens on hover, from the same
	 * pieces (`EntityPreview`, `entityPicture`, `pageOf`). A person picked here and a person on a
	 * file are one thing, so they look like one thing, and pressing either opens them. A file has no
	 * page of its own: its chip opens the file, at the address every file opens at.
	 *
	 * Starting the swap is Send, Receive or Exchange, like the Swap page's three doors: Send is the
	 * picks, the tunnel that hosts and Start; Receive is the join, a pasted token, a folder and the
	 * tunnel this side dials through; Exchange is Send with a folder for what they send back, or,
	 * when they got the token, the join with the picks kept for what this side sends them
	 * (`keepExchangePicks`). Each is complete where it is, so nobody has to leave the drawer for the
	 * page to do the other half.
	 */
	import { afterNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import {
		Button,
		Chip,
		ChipRow,
		ConfirmDialog,
		Drawer,
		FirstFewEach,
		SectionHeading,
		ShowMore,
		Tabs,
		Tooltip
	} from '$lib/components/common';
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

	// Who the mode belongs to and when it ends are `SwapModeKeeper`'s, mounted outside the shell
	// this drawer stands in, so a sign-out or a lock that takes the shell down still reaches them.

	/** Each kind's heading and glyph, in the order they are listed. */
	const KINDS: readonly { kind: SwapKind; heading: string; icon: IconName }[] = [
		{ kind: 'person', heading: 'People', icon: 'person' },
		{ kind: 'site', heading: 'Sites', icon: 'public' },
		{ kind: 'tag', heading: 'Tags', icon: 'shoppingmode' },
		{ kind: 'collection', heading: 'Collections', icon: 'box' },
		{ kind: 'photo_set', heading: 'Photo Sets', icon: 'photo_library' },
		/* The songs picked, under the Music page's own word and glyph. */
		{ kind: 'song', heading: 'Music', icon: 'music_note_2' },
		{ kind: 'folder', heading: 'Folders', icon: 'folder' },
		{ kind: 'asset', heading: 'Files', icon: 'article' }
	];

	/* The kinds with a page that a swap can carry: every one, a song among them. */
	type SwappedEntity = Extract<EntityKind, SwapKind>;

	const ENTITIES: ReadonlySet<string> = new Set<SwappedEntity>([
		'person',
		'site',
		'tag',
		'collection',
		'photo_set',
		'song'
	]);

	/** The kind as an entity with a page and a picture, or null for a file (or any pick that is
	 *  not one): those are drawn as a plain chip, a file's opening the file. */
	function entityOf(kind: SwapKind): SwappedEntity | null {
		return ENTITIES.has(kind) ? (kind as SwappedEntity) : null;
	}

	/* What each picked thing is called NOW. A pick keeps its id and the name it had when it was
	   pressed, and that copy lives as long as the tab: a Site renamed on its own page would go on
	   reading its old name here for the rest of the session. So the names are asked for whenever
	   the picks change and whenever the library does, and the copy is drawn only until the first
	   answer lands (and for a thing the answer does not name: gone, or never this account's). */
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

	/* A long group shows its first few chips and the next few a press, so Start stays in reach
	   however much is picked. */
	const chipSteps = new FirstFewEach();

	const groups = $derived(
		KINDS.map((one) => {
			const picks = swapMode.picks.filter((pick) => pick.kind === one.kind);
			const steps = chipSteps.of(one.kind, () => picks.length);
			return { ...one, picks, steps, shown: picks.slice(0, steps.shown) };
		}).filter((one) => one.picks.length > 0)
	);

	/* A guest starts no swap: what a guest picks is what the request asks for. The way in is a
	   phone's (`/swap`), so a window that is not one any more has no mode to hold. */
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

	/** Send the picks, receive what somebody else sends, or both: the Swap page's three doors. */
	const DIRECTIONS = [
		{ id: 'send', label: 'Send' },
		{ id: 'receive', label: 'Receive' },
		{ id: 'both', label: 'Exchange' }
	];
	let direction = $state('send');
	/* What the picks offer, as the server is sent them: one array per change of the picks, not one
	   per read, so the weigh's wait for the picks to settle sees one change for one pick. */
	const picked = $derived(swapMode.chosen());
	/* Under Exchange: pasting the token they got, rather than getting one. */
	let pasting = $state(false);
	/* Under Receive: getting a token for them to join with, rather than pasting theirs. */
	let asking = $state(false);

	/* The doors are drawn once the mode has been entered, and kept after, so the drawer closes
	   with them still in it. Mounted with the drawer shut, on every page of every account, they
	   would ask the tunnels and the download folders at each load: work nobody asked for, and for
	   a guest refusals in the console, since swapping is an admin's. */
	let entered = $state(false);
	/* Whether leaving the mode is being asked. */
	let leaving = $state(false);
	$effect(() => {
		if (swapMode.on) entered = true;
		else leaving = false;
	});

	/* A phone picks with the drawer folded to a bar, and what it holds comes up over the wall. */
	const up = $derived(swapMode.on && (!phoneWidth.yes || swapMode.reviewing));
	const picks = $derived(
		swapMode.picks.length > 0 ? `${counted(swapMode.picks.length)} picked` : 'Nothing picked'
	);

	function fold(): void {
		swapMode.reviewing = false;
	}

	/* A pick's page, its file or Settings, opened from the drawer, is not left under it. The tour's
	   own way here is a `goto`, with the drawer up. */
	const covered = $derived(standsAside(page.state));
	afterNavigate(({ type }) => {
		if (type !== 'goto') fold();
	});
	$effect(() => {
		if (covered) fold();
	});

	/* Under the drawer's own layer, so Back folds it first. A file or Settings over the page is a
	   step in history, which Back takes. */
	closesOnBack({ open: () => swapMode.on && !covered, close: () => (leaving = true) });

	/* The first swap's tour, the first time the drawer opens, once its doors are drawn. */
	$effect(() => {
		if (up && !asks) void tick().then(() => guide.offer('tour.first_swap'));
	});

	function joined(sessionId: string): void {
		swapMode.leave();
		void goto(`/swap?${new URLSearchParams({ session: sessionId })}`);
	}

	/* Joined under Exchange: the picks are what this side sends them, so they are kept for the
	   session before leaving the mode takes them away. */
	function joinedExchange(sessionId: string): void {
		keepExchangePicks(
			sessionId,
			swapMode.picks.map(({ kind, id, name }) => ({ kind, id, name }))
		);
		swapMode.leave();
		void goto(`/swap?${new URLSearchParams({ session: sessionId, exchange: '1' })}`);
	}
</script>

<!--
	On a phone the drawer is a sheet over the page, and while somebody picks it is folded to one bar
	over the tabs, so the wall keeps the screen. Beside the page it would leave the wall a column too
	narrow for a file to be pressed.
-->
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
		<!-- One group per kind and one for starting the swap, a gap between groups: a heading
		     owns only the space under it, so without this each heading would stand on the
		     chips above it. -->
		<div class="groups">
			{#if swapMode.picks.length === 0}
				<p class="lede">
					Press files, People, Sites, tags, Collections, Photo Sets and songs to add them to the
					swap. Press the same thing again to remove it.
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
						{direction === 'both' ? 'Start the exchange' : 'Start the swap'}
					</SectionHeading>
					<Tabs
						look="segmented"
						size="panel"
						tabs={DIRECTIONS}
						bind:value={direction}
						label="Send or receive"
					>
						{#snippet pane(which)}
							<!-- Only the pane on show is drawn. `Tabs` draws every pane in its travelling
							     row, so each one's form would be mounted at the same time: one pick weighed by the
							     Send and the Exchange panes both, and the tunnels read once per pane. -->
							{#if which !== direction}
								<!-- Not on show: nothing asked for. -->
							{:else if which === 'receive' && asking}
								<p class="lede">
									Send the token Sift gives you to the other person, who then offers files. You take
									what you want, and nothing of yours is offered.
								</p>
								<SwapLaunch chosen={[]} onstarted={started} way="receive" />
								<div class="instead">
									<Button tone="quiet" onclick={() => (asking = false)}>Join a swap instead</Button>
								</div>
							{:else if which === 'receive'}
								<JoinSwap framed={false} onjoined={joined} />
								<div class="instead">
									<Button tone="quiet" onclick={() => (asking = true)}>
										Start the swap instead
									</Button>
								</div>
							{:else if which === 'both' && pasting}
								<p class="lede">
									Paste the token the other person sent you. After you've both compared the code,
									Sift offers what you chose.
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
			<!-- Says both things it does: the picks go with the mode. -->
			<Button tone="quiet" onclick={() => swapMode.leave()}>
				Deselect all and leave swap mode
			</Button>
		{/snippet}
	</Drawer>

	<ConfirmDialog
		bind:open={leaving}
		title="Leave swap mode?"
		consequence="Everything you picked is deselected. Pressing a file opens it again."
		confirmLabel="Deselect all and leave"
		cancelLabel="Keep picking"
		destructive={false}
		onconfirm={() => swapMode.leave()}
	/>
</div>

<style>
	/* A box for the drawer's height and layer to be set on: it draws no box of its own. */
	.swap-drawer {
		display: contents;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.swap-drawer {
			--drawer-height: calc(100% - var(--safe-top) - var(--space-10));
			/* A sheet's layer, so the first swap's tour is drawn over what it points at. */
			--z-menu: var(--z-dialog-sheet);
		}
	}

	/* The row over the tabs, so the wall ends above it. */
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

	/* The stroke up is script's, as on a sheet's head. */
	.pull {
		flex: 1;
		min-inline-size: 0;
		cursor: pointer;
		touch-action: none;
	}

	/* A stroke is never read from a control, so the press is the bar's and the button only names it. */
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

	/* A column, as the drawer's own content box is: a chooser in a group stretches to the
	   drawer's width. */
	.groups section {
		display: flex;
		flex-direction: column;
	}

	/* The hover card's trigger, wrapping the chip, held to the width the player's Enrichment rows
	   hold the same chip to, so a long name is cut the same way in both. */
	.hovered {
		display: flex;
		max-inline-size: 16ch;
	}

	.lede {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	/* Exchange's other half, offered under the half on show: a press, at the right. */
	.instead {
		display: flex;
		justify-content: flex-end;
		margin-block-start: var(--space-3);
	}
</style>
