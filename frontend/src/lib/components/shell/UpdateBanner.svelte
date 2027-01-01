<script lang="ts">
	/* NOT ON THE GALLERY: it draws nothing of its own; the Notice it offers is drawn there. */
	import { onMount } from 'svelte';
	import { session } from '$lib/shell/session.svelte';
	import { markSeen, seenFor } from '$lib/shell/interface-state.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import { updates } from '$lib/shell/updates.svelte';
	import { notices } from '$lib/tips/notices.svelte';
	import { NOTICE_WORDS } from '$lib/tips/notice-words';

	onMount(() => {
		if (session.isAdmin) void updates.load();
	});

	$effect(() => {
		const latest = updates.state?.latest_version;
		if (!session.isAdmin || !updates.shouldNotify || !latest) {
			notices.withdraw('notice.new_version');
			return;
		}
		const words = NOTICE_WORDS.newVersion;
		void notices.offer({
			id: 'notice.new_version',
			occasion: latest,
			badge: words.badge(latest),
			tone: 'new',
			sentence: words.sentence(latest),
			action: words.action,
			onaction: () => openSettings('updates', 'updates.version'),
			onclose: () => void updates.dismiss()
		});
	});

	$effect(() => {
		const known = updates.state;
		if (!session.isAdmin || !known?.current_version) return;
		const hasNotes = !known.notes && known.installed_notes.trim() !== '';
		void sayUpdated(known.current_version, hasNotes, known.last_checked > 0 || !!known.last_check);
	});

	async function sayUpdated(current: string, hasNotes: boolean, checked: boolean): Promise<void> {
		let seen: string | null;
		try {
			seen = await seenFor('notice.updated');
		} catch {
			return;
		}
		if (seen === null) {
			markSeen('notice.updated', current);
			return;
		}
		if (!hasNotes && !checked) return;
		const words = hasNotes ? NOTICE_WORDS.updated : NOTICE_WORDS.updated.noNotes;
		void notices.offer({
			id: 'notice.updated',
			occasion: current,
			badge: words.badge(current),
			tone: 'new',
			sentence: words.sentence(current),
			action: words.action,
			onaction: () => openSettings('updates', hasNotes ? 'notes-heading' : 'updates.version')
		});
	}
</script>
