<script lang="ts">
	/*
	 * On the DESIGN GALLERY with a stand-in list per state.
	 *
	 * The envelope: the signed-in User's own messages, its badge the unread count (none at nought).
	 * A press opens the panel, and on a phone a sheet; the pointer resting on it names it.
	 */
	import { Button, Popover, Tooltip } from '$lib/components/common';
	import { inbox as live, type InboxLike } from '$lib/messages/inbox.svelte';
	import MessagesPanel from '$lib/messages/MessagesPanel.svelte';
	import { MESSAGES, badgeOf } from '$lib/messages/messages-words';

	interface Props {
		/** Whose list: the live one, or a stand-in on the gallery. */
		inbox?: InboxLike;
		open?: boolean;
	}

	let { inbox = live, open = $bindable(false) }: Props = $props();

	let now = $state(Date.now() / 1000);

	$effect(() => {
		if (inbox === live) live.follow();
	});

	function opened(isOpen: boolean) {
		if (isOpen) {
			now = Date.now() / 1000;
			void inbox.open();
		} else inbox.close();
	}
</script>

<Popover
	bind:open
	onOpenChange={opened}
	side="bottom"
	align="end"
	sideOffset={8}
	label={MESSAGES.title}
	width="min(26rem, calc(100vw - 2 * var(--space-4)))"
	fromTheBar
>
	{#snippet trigger({ props })}
		<span class="envelope">
			<Tooltip label={MESSAGES.title} placement="bottom">
				<Button {...props} tone="ghost" icon="mail" aria-label={MESSAGES.envelope(inbox.unread)} />
			</Tooltip>
			{#if inbox.unread > 0}
				<span class="badge" aria-hidden="true"><span>{badgeOf(inbox.unread)}</span></span>
			{/if}
		</span>
	{/snippet}

	<MessagesPanel {inbox} {now} onleave={() => (open = false)} />
</Popover>

<style>
	.envelope {
		position: relative;
		display: inline-flex;
	}

	/* The count over the envelope's corner, in the accent; tabular, since it changes. It takes no
	   press: the envelope under it does. */
	.badge {
		position: absolute;
		inset-block-start: 0;
		inset-inline-end: 0;
		display: grid;
		place-items: center;
		min-inline-size: var(--space-4);
		block-size: var(--space-4);
		border-radius: var(--radius-full);
		background: var(--sift-accent);
		color: var(--primary-foreground);
		font: var(--text-micro);
		font-variant-numeric: tabular-nums;
		pointer-events: none;
	}

	.badge > span {
		margin-inline: calc(var(--space-1) / 2);
	}
</style>
