(function () {
    var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

    function today() {
        var d = new Date();
        return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0');
    }
    function parse(s) {
        var p = s.split('-');
        return { y: Number(p[0]), m: Number(p[1]) };
    }
    function label(s) {
        if (!s) return '';
        if (s === 'now') return 'Now';
        var d = parse(s);
        return MONTHS[d.m - 1] + ' ' + d.y;
    }
    function months(a, b) {
        if (!a || !b) return null;
        var x = parse(a), y = parse(b === 'now' ? today() : b);
        return (y.y - x.y) * 12 + (y.m - x.m);
    }
    function length(n) {
        return n == null ? '—' : Math.floor(n / 12) + ':' + String(n % 12).padStart(2, '0');
    }

    var rows = document.querySelectorAll('.tracks button.row');
    var first = null;
    rows.forEach(function (row) {
        var start = row.dataset.start, end = row.dataset.end;
        if (start && (!first || start < first)) first = start;
        var years = [label(start), label(end)].filter(Boolean).join(' – ');
        row.querySelector('.yrs').textContent = years;
        row.querySelector('.dur').textContent = length(months(start, end));
        row.addEventListener('click', function () {
            var open = row.classList.toggle('open');
            row.setAttribute('aria-expanded', open);
            if (row.classList.contains('now')) setIcon(open);
        });
    });

    var icon = document.getElementById('play-icon');
    var play = document.getElementById('play');
    var current = document.querySelector('.tracks .now');
    function setIcon(open) {
        icon.setAttribute('d', open ? 'M6 4h4v16H6zM14 4h4v16h-4z' : 'M7 4l14 8-14 8z');
    }
    play.addEventListener('click', function () { current.click(); });

    document.getElementById('total').textContent = length(months(first, 'now'));
    setTimeout(function () { document.getElementById('progress').style.width = '100%'; }, 300);
})();
