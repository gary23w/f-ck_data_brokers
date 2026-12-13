"""Email and web addresses, read the way registries and brokers actually write them."""

import email.utils
import re


def clean_email(value):
    # Only from the start of a run of address letters: a start inside one finds nothing the first did not, and trying
    # each made a long unbroken line cost the square of its length.
    found = re.search(r'(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', str(value or ''))
    return found.group(0).lower() if found else ''


def email_domain(address):
    found = clean_email(address)
    return found.rsplit('@', 1)[1] if '@' in found else ''


def sender(header):
    """Who a mail is from: the address inside <...>. One written into the name in front of it is not the sender:
    "privacy@broker.example" <someone@elsewhere.example> is someone@elsewhere.example."""
    return email.utils.parseaddr(str(header or ''))[1].strip().lower()


def plain_domain(address):
    """The domain of an address, only when all of it is a plain domain name. clean_email stops at the first character
    it does not take, so x@broker.example_x.elsewhere.example, or the same with a Cyrillic letter, reads as broker.example;
    here such a domain reads as nothing, so it never passes for the broker's."""
    local, _, domain = str(address or '').strip().lower().rpartition('@')
    return domain if local and re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}', domain) else ''


def printable(text):
    """Words from a registry, a web page or a mail, safe to show: a control character in them could redraw or retitle the
    window they are printed in."""
    return re.sub(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]', ' ', str(text))


def web_address(value):
    """A plain web address, or nothing. Brokers often register theirs as "www.example.com" with no https:// in front."""
    url = str(value or '').strip().rstrip(';,.')
    if url and not re.match(r'https?://', url, re.IGNORECASE) and re.match(r'[A-Za-z0-9][A-Za-z0-9.-]*\.[A-Za-z]{2,}(?:[/?#][^\s"<>]*)?$', url):
        url = 'https://' + url
    return url if re.match(r'https?://[^\s"<>]+$', url, re.IGNORECASE) else ''


def form_url(broker):
    """Where the broker takes privacy requests: its registered privacy page, or failing that its website. Always https:
    the person types their name and address into this page, and a registry that wrote http:// would send that unencrypted."""
    url = web_address(broker.get('rights_url')) or web_address(broker.get('website'))
    return re.sub(r'^http://', 'https://', url, flags=re.IGNORECASE)
