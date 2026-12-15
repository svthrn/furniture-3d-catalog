document.querySelectorAll('.photo-ar').forEach(button => {
    const {ios, glb} = button.dataset;
    const dialog = document.getElementById(button.getAttribute('aria-controls'));
    const link = document.createElement('a');
    if (ios && link.relList.supports('ar')) {
        link.rel = 'ar';
        link.href = ios;
        const icon = new Image(1, 1);
        icon.alt = '';
        icon.src = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==';
        link.append(icon, 'AR');
    } else if (glb && /Android/i.test(navigator.userAgent)) {
        const file = encodeURIComponent(new URL(glb, location.href).href);
        const fallback = dialog.querySelector('a').href;
        link.href = 'intent://arvr.google.com/scene-viewer/1.0?file=' + file +
            '&mode=ar_preferred&resizable=false#Intent;scheme=https;package=com.google.android.googlequicksearchbox;' +
            'action=android.intent.action.VIEW;S.browser_fallback_url=' + encodeURIComponent(fallback) + ';end;';
        link.textContent = 'AR';
    } else {
        button.addEventListener('click', () => dialog.showModal());
        return;
    }
    link.className = button.className;
    button.replaceWith(link);
});
