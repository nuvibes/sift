<script lang="ts">
	/* NOT ON THE GALLERY: the phone tab bar is a singleton the layout renders, fixed to the bottom of the window and hidden on anything but a phone; a second one would duplicate it. */

	import { page } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { inbox } from '$lib/messages/inbox.svelte';
	import UnreadBadge from '$lib/messages/UnreadBadge.svelte';
	import { MESSAGES } from '$lib/messages/messages-words';
	import { session } from '$lib/shell/session.svelte';
	import { MOBILE_TABS, isTabActive } from './nav';

	const pathname = $derived(page.url.pathname);

	const tabs = $derived(MOBILE_TABS.filter((item) => !item.admin || session.isAdmin));

	$effect(() => {
		if (phoneWidth.yes) inbox.follow();
	});
</script>

<nav class="tabs" aria-label="Main" data-phone-tabs>
	{#each tabs as item (item.href)}
		{@const active = isTabActive(item, pathname)}
		{@const unread = item.id === 'more' ? inbox.unread : 0}
		<a
			href={item.href}
			class="tab"
			class:active
			aria-current={active ? 'page' : undefined}
			aria-label={unread > 0 ? `${item.label}, ${MESSAGES.envelope(unread)}` : undefined}
		>
			<span class="lit">
				<span class="glyph">
					<Icon name={item.icon} filled={active} size={20} />
					<span class="corner"><UnreadBadge {unread} /></span>
				</span>
			</span>
			<span>{item.label}</span>
		</a>
	{/each}
</nav>

<style>
	.tabs {
		grid-area: tabs;
		display: none;
		background: var(--sift-surface-1);
		border-top: 1px solid var(--border);
		padding-bottom: var(--safe-bottom);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.tabs {
			display: flex;
		}
	}

	.tab {
		flex: 1;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: var(--space-half);
		min-height: var(--tab-bar-height);
		color: var(--sift-ink-2);
		text-decoration: none;
		font: var(--text-label);
		transition: color var(--dur-instant) var(--ease);
	}

	.glyph {
		position: relative;
		display: inline-flex;
	}

	.corner {
		position: absolute;
		inset-block-end: calc(100% - var(--space-3));
		inset-inline-start: calc(100% - var(--space-2));
	}

	@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px) {
		.tab {
			flex-direction: row;
			gap: var(--space-2);
		}
	}

	.lit {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		inline-size: var(--space-12);
		block-size: calc(var(--space-6) + var(--space-1));
		border-radius: var(--radius-full);
		transition: background-color var(--dur-instant) var(--ease);
	}

	.tab.active {
		color: var(--sift-accent-text);
	}

	.tab.active .lit {
		background: var(--sift-accent-bg);
	}
</style>
