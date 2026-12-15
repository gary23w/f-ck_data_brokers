"""Structural checks shared by restored state, exports and delivery."""

import re

from . import clock


def timestamp(value):
    return type(value) is int and 0 < value <= 253402300799


def outcome(request):
    events = request['responses']
    return events[-1]['kind'] if all(e['kind'] == 'acknowledged' for e in events[:-1]) else 'multiple replies'


def approved(parent, digest):
    return (bool(digest) and parent.get('approval') == 'manual'
            and parent.get('reason') == 'Explicit user approval'
            and 'automatic' not in parent and 'auto_delete' not in parent
            and timestamp(parent.get('approved_at'))
            and parent['sent_at'] <= parent['responses'][-1]['at'] <= parent['approved_at'] <= clock.now()
            and parent.get('approved_digest') == parent.get('reviewed') == digest)


SEQUENTIAL = 'access-then-delete'
APPROVAL = {'approval', 'approved_digest', 'approved_at', 'automatic', 'reason'}
FIELDS = APPROVAL | {'stage', 'mode', 'parent', 'deletion', 'recipient', 'identity', 'drafted_at',
                     'responses', 'review_hold', 'reviewed', 'reviewed_copy', 'sending', 'auto_delete'}


def staged(request, ref):
    return (isinstance(request, dict) and request.get('ref') == ref
            and isinstance(ref, str) and re.fullmatch('req-[0-9a-f]{8}', ref)
            and timestamp(request.get('drafted_at'))
            and all(type(request.get(k)) is int and (request[k] == 0 or timestamp(request[k])) for k in ('sent_at', 'due_at'))
            and isinstance(request.get('responses', []), list)
            and all(isinstance(e, dict) and timestamp(e.get('at')) and isinstance(e.get('kind'), str)
                    and isinstance(e.get('digest'), str) and isinstance(e.get('copy', ''), str)
                    for e in request.get('responses', []))
            and all(isinstance(request.get(k), str) and request[k] for k in ('identity', 'recipient', 'broker', 'law', 'subject', 'body', 'state'))
            and ref in request['subject'] and ref in request['body']
            and bool(request['sent_at']) == bool(request['due_at']) and not request.get('via')
            and (not request['sent_at'] or request['drafted_at'] <= request['sent_at'] < request['due_at'])
            and ('reminded' not in request or (request['sent_at'] and timestamp(request['reminded'])))
            and ('sending' not in request or request['sending'] == ('reminder' if request['sent_at'] else 'request'))
            and request['state'] not in ('form', 'form_followup', 'form_blocked')
            and (request['state'] != 'draft' or not request['sent_at'])
            and (request['sent_at'] or request['state'] in ('draft', 'bounced')))


def valid(requests, ref):
    request = requests.get(ref)
    if not isinstance(request, dict) or request.get('ref') != ref:
        return False
    if FIELDS.isdisjoint(request):
        return True
    if not staged(request, ref):
        return False
    if request.get('stage') == 'access':
        if 'parent' in request:
            return False
        if 'deletion' not in request:
            return request.get('mode') in ('access', SEQUENTIAL) and APPROVAL.isdisjoint(request)
        parent_ref, child_ref = ref, request['deletion']
    elif request.get('stage') == 'delete':
        parent_ref, child_ref = request.get('parent'), ref
    else:
        return False
    if not isinstance(parent_ref, str) or not isinstance(child_ref, str):
        return False
    parent, child = requests.get(parent_ref), requests.get(child_ref)
    return (staged(parent, parent_ref) and staged(child, child_ref) and bool(parent['sent_at'])
            and parent.get('stage') == 'access' and child.get('stage') == 'delete'
            and parent.get('mode') == child.get('mode') == SEQUENTIAL
            and parent.get('deletion') == child_ref and child.get('parent') == parent_ref
            and parent_ref in child['body'] and 'parent' not in parent and 'deletion' not in child and APPROVAL.isdisjoint(child)
            and not {'reviewed', 'review_hold', 'reviewed_copy', 'auto_delete'}.intersection(child)
            and all(parent[k] == child[k] for k in ('broker', 'law', 'identity', 'recipient')))
