<script lang="ts">
	/* NOT ON THE GALLERY: the one place the layout draws a Notice; the Notice is drawn there.
	 *
	 * Draws the Notice shown now, and asks the facts no screen of their own offers one for: a Site
	 * waiting for Cookies, new Smart Search models, and swap mode entered with no tunnel. All six
	 * Notices are an admin's: a guest can act on none of them.
	 */
	import { goto } from '$app/navigation';
	import Notice from '$lib/components/common/Notice.svelte';
	import { swapTunnels } from '$lib/components/swap/swap';
	import { imports } from '$lib/library/imports.svelte';
	import { semanticStatus } from '$lib/search/semantic.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import { session } from '$lib/shell/session.svelte';
	import { swapMode } from '$lib/swap/mode.svelte';
	import { NOTICE_WORDS } from '$lib/tips/notice-words';
	import { notices } from '$lib/tips/notices.svelte';
	import { dialogs } from '$lib/tips/dialogs.svelte';
	import { guide } from '$lib/tips/guide.svelte';

	/* A Notice waits while a tour walks: one tip over the page at a time. */
	const showing = $derived(session.isAdmin && guide.tour === null ? notices.showing : null);
	const anchor = $derived(
		showing?.at ? document.querySelector<HTMLElement>(`[data-tip="${showing.at}"]`) : null
	);

	$effect(() => {
		const sites = imports.sitesWaiting;
		if (!session.isAdmin || sites.length === 0) {
			notices.withdraw('notice.cookies_waiting');
			return;
		}
		const words = NOTICE_WORDS.cookiesWaiting;
		void notices.offer({
			id: 'notice.cookies_waiting',
			occasion: 'seen',
			badge: words.badge,
			tone: 'off',
			sentence: words.sentence(sites.map((one) => one.name)),
			action: words.action,
			onaction: () => void goto('/downloads?show=needs')
		});
	});

	$effect(() => {
		if (session.isAdmin) void offerNewModels();
	});

	async function offerNewModels(): Promise<void> {
		let offered: string | null = null;
		try {
			const status = await semanticStatus();
			offered = status.switch && !status.switch.under_way ? status.switch.target : null;
		} catch {
			return;
		}
		if (offered === null) return;
		const words = NOTICE_WORDS.modelsChanged;
		void notices.offer({
			id: 'notice.models_changed',
			occasion: offered.replace(/[^A-Za-z0-9._-]/g, '-').slice(0, 64),
			badge: words.badge,
			tone: 'new',
			sentence: words.sentence,
			action: words.action,
			onaction: () => openSettings('semantic', 'semantic.switch')
		});
	}

	$effect(() => {
		if (session.isAdmin && swapMode.on) void offerTunnel();
		else notices.withdraw('notice.swap_no_tunnel');
	});

	async function offerTunnel(): Promise<void> {
		try {
			if ((await swapTunnels()).length > 0) return;
		} catch {
			return;
		}
		const words = NOTICE_WORDS.swapNoTunnel;
		void notices.offer({
			id: 'notice.swap_no_tunnel',
			occasion: 'seen',
			badge: words.badge,
			tone: 'off',
			sentence: words.sentence,
			action: words.action,
			onaction: () => openSettings('sites', 'sites.tunnels')
		});
	}
</script>

{#if showing && !dialogs.cover(anchor)}
	{@const one = showing}
	{#key one.id}
		<Notice
			badge={one.badge}
			tone={one.tone}
			sentence={one.sentence}
			action={one.action}
			{anchor}
			onaction={() => notices.press(one.id)}
			onclose={() => notices.close(one.id)}
		/>
	{/key}
{/if}
