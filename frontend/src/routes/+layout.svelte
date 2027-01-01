<script lang="ts">
	import { onMount, untrack } from 'svelte';

	import '$lib/generated/fonts.css';
	import '../app.css';

	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { capture } from '$lib/capture/capture.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Toaster from '$lib/components/common/Toaster.svelte';
	import AssetModal from '$lib/components/AssetModal.svelte';
	import MiniPlayer from '$lib/components/player/MiniPlayer.svelte';
	import SettingsModal from '$lib/components/SettingsModal.svelte';
	import DropOverlay from '$lib/components/shell/DropOverlay.svelte';
	import { loadMotionPreference } from '$lib/shell/motion.svelte';
	import { keyboard } from '$lib/shell/keyboard.svelte';
	import { refuseHoldsOnPictures } from '$lib/components/common/menu-touch';
	import MobileTabs from '$lib/components/shell/MobileTabs.svelte';
	import Rail from '$lib/components/shell/Rail.svelte';
	import TopBar from '$lib/components/shell/TopBar.svelte';
	import WindowBar from '$lib/components/shell/WindowBar.svelte';
	import FilterBar from '$lib/components/shell/FilterBar.svelte';
	import DamagedLibraryBanner from '$lib/components/shell/DamagedLibraryBanner.svelte';
	import StaleBuildBanner from '$lib/components/shell/StaleBuildBanner.svelte';
	import UpdateBanner from '$lib/components/shell/UpdateBanner.svelte';
	import NoticeHost from '$lib/components/shell/NoticeHost.svelte';
	import GuideHost from '$lib/components/shell/GuideHost.svelte';
	import SigningReminder from '$lib/components/shell/SigningReminder.svelte';
	import UnlockBanner from '$lib/components/shell/UnlockBanner.svelte';
	import LockTriggers from '$lib/components/vault/LockTriggers.svelte';
	import PinPrompt from '$lib/components/vault/PinPrompt.svelte';
	import AskForSwap from '$lib/components/swap/AskForSwap.svelte';
	import AskAgain from '$lib/components/shell/AskAgain.svelte';
	import SearchOverlay from '$lib/components/shell/SearchOverlay.svelte';
	import SwapDrawer from '$lib/swap/SwapDrawer.svelte';
	import SwapModeKeeper from '$lib/swap/SwapModeKeeper.svelte';
	import { rail } from '$lib/components/shell/rail-state.svelte';
	import { drawnWhileFilled, stage } from '$lib/components/shell/stage.svelte';
	import { matches } from '$lib/shell/shortcuts';
	import Icon from '$lib/components/Icon.svelte';
	import { api, onSessionMoved } from '$lib/api/client';
	import { bridge } from '$lib/bridge';
	import { askSetupAhead, session } from '$lib/shell/session.svelte';
	import { DRAW_WAIT_MS } from '$lib/shell/unreachable';
	import { beatWhileInUse } from '$lib/shell/in-use';
	import { theme } from '$lib/theme/theme.svelte';
	import { vault, vaultPrompt } from '$lib/shell/vault.svelte';
	import { noteAddress } from '$lib/shell/navigation.svelte';
	import { noteWhere, watchVisits } from '$lib/shell/visits';
	import { pageScroll } from '$lib/components/shell/page-scroll';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import {
		downloadChanges,
		jobChanges,
		settingChanges,
		whenChanged
	} from '$lib/library/changes.svelte';
	import { build } from '$lib/shell/build.svelte';
	import { dressTitleBar, markOverlaidWindow } from '$lib/shell/titlebar.svelte';
	import { live } from '$lib/shell/live.svelte';
	import {
		forgetAccountScopedPreferences,
		loadAccountScopedPreferences
	} from '$lib/shell/account-scoped';
	import { closeWhatTheVaultNowHides, forgetVaultScopedCaches } from '$lib/shell/vault-scoped';
	import { lockOnLaunch } from '$lib/shell/vault-preferences';
	import { lockSift } from '$lib/shell/lock-sift';
	import { leaveAssetPanel } from '$lib/player/asset-view';
	import { closeWhatTheVaultHidesInTheWindow } from '$lib/player/popout-window';
	import { tellShellLogDetail } from '$lib/desktop/shell-log-detail';

	let { children } = $props();

	const leave = leaveAssetPanel;

	function onPaste(event: ClipboardEvent) {
		const target = event.target as HTMLElement | null;
		if (
			target?.isContentEditable ||
			['INPUT', 'TEXTAREA', 'SELECT'].includes(target?.tagName ?? '')
		)
			return;
		if (!session.isAdmin) return;
		const data = event.clipboardData;
		if (!data) return;
		const hasUrl = (data.getData('text/uri-list') || data.getData('text/plain')).trim();
		if (!hasUrl && data.files.length === 0) return;
		event.preventDefault();
		void capture.handlePaste(data);
	}

	const ready = $derived(session.viewer !== undefined);

	const AUTH_ROUTES = ['/login', '/setup', '/locked', '/invite'];
	const onAuthScreen = $derived(AUTH_ROUTES.includes(page.url.pathname));
	const SETUP_ASKERS = ['/login', '/setup'];

	const SHELL_ROUTES = ['/connect', '/start', '/library-location'];
	const onShellScreen = $derived(SHELL_ROUTES.includes(page.url.pathname));

	const onPopout = $derived(page.url.pathname === '/popout');

	let gaveUp = $state(false);

	$effect(() => {
		if (onShellScreen) return;
		if (untrack(() => SETUP_ASKERS.includes(page.url.pathname))) askSetupAhead();
		session.begin().catch(() => (gaveUp = !drawn));
	});

	let launched = $state(false);
	let launching = false;

	let screenAsked = $state(false);
	$effect(() => {
		if (launching || onPopout || !ready || !session.isSignedIn) return;
		if (session.viewer?.locked === true) {
			vault.sessionLocked();
			return;
		}
		launching = true;
		void lockOnLaunch(() => vault.lock())
			.catch(() => undefined)
			.finally(() => (launched = true));
	});

	$effect(() => {
		untrack(() => theme.adopt());
	});

	let readFor: string | null | undefined = undefined;

	$effect(() => {
		const who = session.viewer?.id ?? null;
		const known = session.viewer !== undefined;
		const locked = session.viewer?.locked === true;
		untrack(() => {
			if (onShellScreen || !known || locked || who === readFor) return;
			if (readFor !== undefined) forgetAccountScopedPreferences();
			readFor = who;
			if (who === null) return;

			loadAccountScopedPreferences();
		});
	});

	$effect(() => {
		noteAddress(page.url);
	});

	$effect(() => {
		noteWhere({
			route: page.route.id,
			params: page.params,
			search: page.url.searchParams,
			settings: page.state.settings ?? null,
			covered: Boolean(page.state.asset)
		});
	});
	onMount(watchVisits);

	export const snapshot = pageScroll;

	onMount(loadMotionPreference);
	onMount(refuseHoldsOnPictures);

	onMount(() => keyboard.watch());

	onMount(() => {
		const recheck = () => {
			if (onShellScreen || document.visibilityState !== 'visible') return;
			session.load().catch(() => {});
		};
		window.addEventListener('focus', recheck);
		document.addEventListener('visibilitychange', recheck);
		return () => {
			window.removeEventListener('focus', recheck);
			document.removeEventListener('visibilitychange', recheck);
		};
	});

	onMount(() => {
		onSessionMoved(() => void vault.loadAgain());
		return () => onSessionMoved(null);
	});

	let stageBox = $state<HTMLElement | null>(null);

	$effect(() => {
		stage.register(stageBox);
	});

	onMount(() => {
		const unwatch = stage.watch();
		const barKey = (event: KeyboardEvent) => {
			if (!stage.filling) return;
			if (!matches(event, 'stage.toggleBar')) return;
			event.preventDefault();
			stage.toggleBar();
		};
		window.addEventListener('keydown', barKey);
		return () => {
			unwatch();
			window.removeEventListener('keydown', barKey);
		};
	});

	function onShortcut(event: KeyboardEvent) {
		if (matches(event, 'app.shutHidden')) {
			event.preventDefault();
			void lockNow();
			return;
		}
		if (matches(event, 'app.lock')) {
			event.preventDefault();
			void lockSift();
		}
	}

	async function lockNow() {
		const wasOpen = vault.unlocked;
		await vault.lock();
		toasts.show(wasOpen ? 'Hidden is locked' : 'Hidden was already locked', {
			tone: 'success'
		});
	}

	$effect(() => {
		void vault.generation;
		untrack(() => {
			forgetVaultScopedCaches();
			void closeWhatTheVaultNowHides();
			void closeWhatTheVaultHidesInTheWindow();
		});
	});

	$effect(() => {
		if (onShellScreen || onPopout) return;
		if (ready && !session.isSignedIn && !onAuthScreen) {
			void goto('/login', { replace: true });
		}
	});

	const shut = $derived(ready && session.isSignedIn && session.viewer?.locked === true);

	$effect(() => {
		if (shut && !onAuthScreen && !onPopout) void goto('/locked', { replace: true });
	});

	$effect(() => {
		if (ready && (shut || !session.isSignedIn)) void bridge.closePopout();
	});

	function readQueue(): void {
		imports.forgetRefusal();
		void imports.look();
		void imports.readDownloads();
	}

	$effect(() => {
		const account = session.viewer?.id;
		if (!session.adminUnlocked || account === undefined || !screenAsked) return;
		untrack(readQueue);
		return () => imports.stop();
	});

	$effect(() => {
		const account = session.viewer?.id;
		if (!session.adminUnlocked || account === undefined || !screenAsked) return;
		void tellShellLogDetail();
	});

	whenChanged(jobChanges, () => {
		if (!session.adminUnlocked) return;
		imports.heardJobs();
		if (session.secretsLocked) void session.recheck();
	});

	whenChanged(downloadChanges, () => {
		if (session.adminUnlocked) imports.heardDownloads();
	});
	whenChanged(settingChanges, () => {
		if (session.adminUnlocked) imports.heardDownloads();
	});

	$effect(() => {
		if (!session.isSignedIn || session.viewer?.locked === true) return;
		live.start();
		return () => live.stop();
	});

	$effect(() => {
		if (!session.isSignedIn || session.viewer?.locked === true) return;
		return beatWhileInUse();
	});

	$effect(() => {
		void theme.base;
		void theme.accent;
		markOverlaidWindow();
		void dressTitleBar();
	});

	$effect(() => {
		if (!session.isSignedIn || !live.live) return;
		void build.check();
	});

	let firstConnection = true;
	$effect(() => {
		if (!session.isSignedIn || !live.live) return;
		if (firstConnection) {
			firstConnection = false;
			return;
		}
		untrack(() => void session.recheck());
	});

	$effect(() => {
		const account = session.viewer?.id;
		if (account === undefined) {
			rail.release();
			return;
		}
		if (session.viewer?.locked === true) return;
		void rail.hydrate(account);
	});

	const FULL_BLEED_ROUTES = new Set([
		'/browse',
		'/collections',
		'/collections/[id]',
		'/collections/new',
		'/design',
		'/design/bar',
		'/design/charts',
		'/design/saved-filters',
		'/design/insights',
		'/downloads',
		'/favorites',
		'/hidden',
		'/insights',
		'/insights/stats',
		'/insights/recaps',
		'/insights/recaps/[id]',
		'/library',
		'/more',
		'/swap',
		'/loops',
		'/organize',
		'/organize/[queue]',
		'/organize/[queue]/[id]',
		'/organize/may-be/[person]/[pile]',
		'/people',
		'/people/new',
		'/people/[id]',
		'/photo-sets',
		'/photo-sets/new',
		'/photo-sets/[id]',
		'/sites',
		'/sites/new',
		'/sites/[id]',
		'/songs',
		'/songs/new',
		'/songs/[id]',
		'/recent',
		'/remote',
		'/tags',
		'/tags/new',
		'/tags/[id]',
		'/theater'
	]);
	const fullBleed = $derived(FULL_BLEED_ROUTES.has(page.route.id ?? ''));

	const framed = $derived(
		!onShellScreen &&
			!onPopout &&
			!(ready && onAuthScreen) &&
			ready &&
			session.isSignedIn &&
			!shut &&
			launched
	);

	const drawn = $derived(onShellScreen || (ready && (onAuthScreen || onPopout)) || framed);
	const unreachable = $derived(gaveUp && !drawn);

	$effect(() => {
		if (drawn) {
			gaveUp = false;
			return;
		}
		const waited = setTimeout(() => (gaveUp = true), DRAW_WAIT_MS);
		return () => clearTimeout(waited);
	});

	const drawnScreen = $derived(unreachable || (drawn && !onPopout));
	let toldDrawn = false;
	$effect(() => {
		if (framed && !screenAsked) whenOnPage(null, () => (screenAsked = true));
	});
	$effect(() => {
		if (!drawnScreen || toldDrawn) return;
		toldDrawn = true;
		const usable = !framed;
		whenOnPage(onAuthScreen ? 'form' : null, () => {
			bridge.tellDrawn('painted');
			if (usable) bridge.tellDrawn('usable');
		});
	});

	function whenOnPage(selector: string | null, then: () => void, frames = 120) {
		requestAnimationFrame(() => {
			if (selector !== null && frames > 0 && document.querySelector(selector) === null) {
				whenOnPage(selector, then, frames - 1);
				return;
			}
			requestAnimationFrame(then);
		});
	}
	onMount(() => {
		document.dispatchEvent(new Event('sift:started'));
	});
	onMount(() => {
		const firstPicture = (event: Event) => {
			if (!framed || !(event.target instanceof HTMLImageElement)) return;
			if (event.target.closest('main') === null) return;
			document.removeEventListener('load', firstPicture, true);
			requestAnimationFrame(() => bridge.tellDrawn('usable'));
		};
		document.addEventListener('load', firstPicture, true);
		return () => document.removeEventListener('load', firstPicture, true);
	});
	$effect(() => {
		void theme.choice;
		if (!toldDrawn) return;
		requestAnimationFrame(() => bridge.tellDrawn('painted'));
	});
</script>

<svelte:window onpaste={onPaste} onkeydown={onShortcut} />

<svelte:head>
	<title>Sift</title>
</svelte:head>

<WindowBar arrows={framed} />
<SwapModeKeeper />

{#if onShellScreen}
	{@render children()}
	<Toaster />
{:else if unreachable}
	<main class="broken">
		<SectionHeading level={1}>Sift isn't responding</SectionHeading>
		<p>Sift can't connect to the computer running it. It may still be starting.</p>
		<Button onclick={() => location.reload()}>Try again</Button>
	</main>
{:else if onPopout}
	{#if ready && session.isSignedIn && !shut}
		{@render children()}
	{/if}
	<Toaster />
{:else if ready && onAuthScreen}
	<DamagedLibraryBanner />
	{@render children()}
	<Toaster />
{:else if framed}
	<div class="shell">
		<Rail />
		<div class="content">
			<TopBar />
			<div class="screen-box" bind:this={stageBox}>
				<div class="screenbar" class:sent={stage.filling && stage.barHidden}>
					<FilterBar />
				</div>
				<div class="banners">
					<DamagedLibraryBanner />
					<StaleBuildBanner />
					<UnlockBanner />
					<UpdateBanner />
					<NoticeHost />
					<GuideHost />
					<SigningReminder />
				</div>
				<main class:full-bleed={fullBleed}>
					{#if fullBleed}
						{@render children()}
					{:else}
						<Scroller viewportClass="main-scroll">
							<div class="main-inner">{@render children()}</div>
						</Scroller>
					{/if}
				</main>
			</div>

			<SearchOverlay />
		</div>

		<SwapDrawer />

		{#if page.state.asset}
			<AssetModal
				id={page.state.asset}
				startAt={page.state.at ?? null}
				playUntil={page.state.until ?? null}
				onclose={leave}
			/>
		{/if}

		{#if page.state.settings}
			<SettingsModal section={page.state.settings} onclose={leave} />
		{/if}

		<MiniPlayer />

		{#if !keyboard.up}<MobileTabs />{/if}

		<LockTriggers />

		<PinPrompt bind:open={vaultPrompt.asking} reason={vaultPrompt.reason} />

		<AskForSwap />

		<AskAgain />
	</div>
	<div class="toast-home" {@attach drawnWhileFilled}>
		<Toaster />
	</div>
	<DropOverlay />
{/if}

<style>
	.toast-home {
		display: contents;
	}

	.broken {
		grid-template-rows: none;
		display: grid;
		place-items: center;
		align-content: center;
		gap: var(--space-3);
		min-height: 100dvh;
		padding: var(--space-6);
		padding-block-start: calc(var(--window-chrome) + var(--space-6));
		text-align: center;
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.broken p {
		margin-block-start: calc(1em - var(--space-2));
	}

	.shell {
		display: grid;
		/* quirk: A top margin on a child of body collapses through it and makes the document taller than the window */
		padding-block-start: var(--window-chrome);
		/* quirk: A phone's browser can go on answering an old height for a viewport unit */
		height: 100%;
		grid-template-areas: 'rail content';
		grid-template-columns: auto minmax(0, 1fr);
		background: var(--sidebar);
	}

	.content {
		grid-area: content;
		position: relative;
		display: grid;
		grid-template-areas:
			'topbar'
			'stage';
		grid-template-rows: auto minmax(0, 1fr);
		min-inline-size: 0;
		margin: var(--space-2) var(--space-2) 0 0;
		border: 1px solid var(--sift-line);
		border-block-end: 0;
		border-radius: var(--radius-xl) var(--radius-xl) 0 0;
		background: var(--sift-page-fill);
		overflow: hidden;
	}

	.content:has(:global(.frame.on-a-picture)) {
		background: var(--sift-bg);
	}

	.screen-box {
		grid-area: stage;
		position: relative;
		display: grid;
		grid-template-areas:
			'screenbar'
			'banner'
			'main';
		grid-template-rows: auto auto minmax(0, 1fr);
		min-block-size: 0;
	}

	.screenbar {
		grid-area: screenbar;
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
	}

	.banners {
		grid-area: banner;
		min-inline-size: 0;
		padding-inline-end: var(--drawer-beside, 0px);
	}

	main {
		grid-area: main;
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		min-block-size: 0;
	}

	.main-inner {
		padding: var(--space-6);
	}

	main {
		padding-inline-end: var(--drawer-beside, 0px);
	}

	.screen-box:fullscreen {
		background: var(--background);
	}

	.screen-box:fullscreen .main-inner {
		padding: 0;
	}

	.screen-box:fullscreen .screenbar {
		z-index: 20;
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		max-block-size: 50vh;
		animation: descend var(--dur-ambient) var(--ease);
		transition:
			translate var(--dur-slow) var(--ease),
			opacity var(--dur-slow) var(--ease),
			grid-template-rows var(--dur-slow) var(--ease);
	}

	.screen-box:fullscreen .screenbar.sent {
		grid-template-rows: minmax(0, 0fr);
		translate: 0 -100%;
		opacity: 0;
		visibility: hidden;
		transition:
			translate var(--dur-slow) var(--ease-in),
			opacity var(--dur-slow) var(--ease-in),
			grid-template-rows var(--dur-slow) var(--ease-in),
			visibility var(--dur-slow) var(--ease-in);
	}

	:global(:root[data-motion='reduce']) .screen-box:fullscreen .screenbar {
		animation-name: appear;
	}

	main.full-bleed {
		display: flex;
		flex-direction: column;
		min-height: 0;
		padding: 0;
		padding-inline-end: var(--drawer-beside, 0px);
		overflow: hidden;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.shell {
			grid-template-areas:
				'content'
				'swap'
				'tabs';
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: minmax(0, 1fr) auto auto;
			padding-inline: var(--safe-left) var(--safe-right);
		}

		.content {
			margin: 0;
			border: 0;
			border-radius: 0;
		}

		main {
			padding: var(--space-4);
		}
	}
</style>
