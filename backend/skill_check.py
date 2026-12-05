"""Stage 5.3 deterministic checks using temporary Skills/tasks; no real-model claims.

Protocol stubs below test persistence boundaries only. Real model acceptance is
recorded separately in docs/验收, with actual tool calls and reports.
"""
import copy
import json
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from . import agent, db, skill_loader as skills, tasks
from .init_data import initialize_demo


def write_skill(root, name, domain="nutrition", description="用于验证分析方法", body="# 方法\n只使用实际工具结果。"):
    folder = root / name
    folder.mkdir(exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\ndomain: {domain}\n---\n\n{body}\n")


def names(snapshot):
    return {entry["name"] for entry in snapshot["skills"]}


def rejected(call, text=None):
    try:
        call()
    except ValueError as exc:
        if text:
            assert text in str(exc), str(exc)
    else:
        raise AssertionError("Expected explicit rejection")


def main():
    formal = {"nutrition_assessment", "feeding_adjustment", "environment_assessment", "heat_impact_analysis", "reproduction_assessment", "sow_selection", "production_comparison", "market_planning", "same_house_comparison", "production_anomaly"}
    snapshot = skills.discover_skills()
    assert not snapshot["errors"] and formal <= names(snapshot)
    assert not names(snapshot) & {"nutrition", "environment", "breeding", "production", "diet_assessment"}
    assert "analyze_temporary_nutrition" not in agent.TOOL_REGISTRY
    assert agent.saved_tool_permissions({"server_allowed_tools": ["find_objects", "analyze_temporary_nutrition"]}) == {"find_objects"}
    with tempfile.TemporaryDirectory(prefix="xumu-skill-check-") as folder:
        folder = Path(folder); root = folder / "skills"
        root.mkdir()
        write_skill(root, "method_a", body="# 测试方法\n固定的测试正文")
        write_skill(root, "method_b", domain="environment")
        original_text = (root/"method_a"/"SKILL.md").read_text()
        path = folder / "test.sqlite3"; initialize_demo(path)
        with patch.object(skills, "ROOT", root):
            first = skills.discover_skills()
            write_skill(root, "nutrition_extra", body="# 特别方法\nBODY_ONLY_MARKER，不执行unregistered_tool。")
            write_skill(root, "combined", domain="cross_domain")
            snapshot = skills.discover_skills()
            assert names(snapshot) == names(first) | {"nutrition_extra", "combined"}
            metadata = skills.catalog_metadata(snapshot)
            assert all(set(x) == {"name", "description", "domain"} for x in metadata)
            assert "BODY_ONLY_MARKER" not in json.dumps(snapshot)
            write_skill(root, "nutrition_extra", description="修改后的描述", body="# 新正文")
            assert next(x for x in skills.discover_skills()["skills"] if x['name']=='nutrition_extra')['description']=="修改后的描述"
            rejected(lambda: skills.load_skill('nutrition_extra', loaded_skills=set(), snapshot=snapshot), '变化')
            loaded = set(); result = skills.load_skill('method_a', loaded_skills=loaded, snapshot=snapshot)
            assert result['content'].startswith('# 测试方法') and loaded == {'method_a'}
            (root/'method_a'/'SKILL.md').unlink()
            repeated = skills.load_skill('method_a', loaded_skills=loaded, snapshot=snapshot)
            assert repeated['already_loaded'] and 'content' not in repeated and repeated['sha256']==result['sha256']
            assert 'method_a' not in names(skills.discover_skills())
            rejected(lambda: skills.load_skill('method_a', loaded_skills=set(), snapshot=snapshot), '删除')
            for name in ('../nutrition', '/etc/passwd', 'nutrition/SKILL.md', 'UNKNOWN', 'missing'):
                rejected(lambda: skills.load_skill(name, loaded_skills=set(), snapshot=snapshot))
            (root/'method_a'/'SKILL.md').write_text(original_text)
            for name, content in {
                'bad_yaml':'---\nname: [\n---\nbody',
                'deep_yaml':'---\nname: deep_yaml\ndescription: '+ '['*600+'x'+']'*600+'\ndomain: nutrition\n---\nbody',
                'bad_keys':'---\nname: bad_keys\nname: bad_keys\ndescription: test\ndomain: nutrition\n---\nbody',
                'bad_domain':'---\nname: bad_domain\ndescription: test\ndomain: arbitrary\n---\nbody',
                'bad_empty':'---\nname: bad_empty\ndescription: test\ndomain: nutrition\n---\n',
                'bad_description':'---\nname: bad_description\ndescription: ""\ndomain: nutrition\n---\nbody',
                'mismatch':'---\nname: different\ndescription: test\ndomain: nutrition\n---\nbody',
                'unsafe':'---\nname: unsafe\ndescription: !!python/object/apply:os.system [echo bad]\ndomain: nutrition\n---\nbody',
                'alias':'---\nname: alias\ndescription: &x test\ndomain: *x\n---\nbody',
                'huge':'x'*(skills.MAX_FILE_BYTES+1),
            }.items():
                (root/name).mkdir();(root/name/'SKILL.md').write_text(content)
            outside=folder/'outside';outside.mkdir();write_skill(outside,'escape')
            (root/'escape').symlink_to(outside/'escape',target_is_directory=True)
            (root/'filelink').mkdir();(root/'filelink'/'SKILL.md').symlink_to(root/'method_a'/'SKILL.md')
            invalid=skills.discover_skills()
            assert names(invalid)==names(snapshot) and len(invalid['errors'])==12
            # Duplicate names cannot silently win by directory order.
            (root/'duplicate').mkdir();(root/'duplicate'/'SKILL.md').write_text((root/'method_a'/'SKILL.md').read_text())
            dup=skills.discover_skills()
            assert 'method_a' not in names(dup) and sum('Skill名称重复' in e['error'] for e in dup['errors'])==2
            shutil.rmtree(root/'duplicate')
            with patch.object(skills, 'MAX_ENTRIES', 1):assert skills.discover_skills()['errors'] and not skills.discover_skills()['skills']
            with patch.object(skills, 'MAX_DIRECTORY_BYTES', 100):assert any('读取限制' in e['error'] for e in skills.discover_skills()['errors'])
            with patch.object(skills, 'MAX_SKILLS', 1):assert len(skills.discover_skills()['skills'])==1
            with patch.object(skills, 'MAX_CATALOG_BYTES', 10):assert not skills.discover_skills()['skills']
            write_skill(root, 'nutrition', body='# 已注入的旧正文')
            legacy_snapshot = skills.discover_skills(); legacy_loaded = set()
            old_body = skills.load_skill('nutrition', loaded_skills=legacy_loaded, snapshot=legacy_snapshot)
            shutil.rmtree(root/'nutrition')
            assert 'nutrition' not in names(skills.discover_skills())
            rejected(lambda: skills.load_skill('nutrition', loaded_skills=set(), snapshot=legacy_snapshot), '删除')
            assert skills.load_skill('nutrition', loaded_skills=legacy_loaded, snapshot=legacy_snapshot)['already_loaded']
            assert old_body['content'] == '# 已注入的旧正文'
            print('PASS: dynamic add/edit/delete, same/cross domain, bounded metadata/body/catalog, malformed YAML, duplicate names, traversal, symlinks and changed files.')

            allowed=set(agent.TOOL_REGISTRY); loaded=set(); snap=skills.discover_skills()
            nutrition={'batch_id':'PG-001','start':'2026-08-09','end':'2026-08-15'}
            def execute(name, args, permitted=allowed):
                return agent.execute_tool(name,json.dumps(args),allowed_tools=permitted,path=path,loaded_skills=loaded,skill_snapshot=snap)
            assert execute('analyze_nutrition',nutrition)['status']=='success' and not loaded
            assert execute('load_skill',{'name':'nutrition_extra'})['status']=='success'
            assert execute('unregistered_tool',{})['status']=='error'
            assert execute('analyze_nutrition',nutrition,{'load_skill'})['status']=='error'
            assert execute('execute_readonly_sql',{'sql':'SELECT * FROM decision_tasks'})['status']=='error'
            assert execute('load_skill',{'name':'combined','path':'/tmp'})['status']=='error'
            assert allowed==set(agent.TOOL_REGISTRY)

            # Exercise the real runtime/persistence with a deterministic native-protocol
            # stand-in, explicitly separate from the real API acceptance runs.
            requests=[]
            steps=[ [('load_skill',{'name':'method_a'}),('analyze_nutrition',nutrition),('load_skill',{'name':'combined'})],
                    [('ask_user',{'question':'请补充采食量'})],
                    [('load_skill',{'name':'method_a'}),('analyze_nutrition',nutrition)], '依据真实计算完成。' ]
            def completion(**kwargs):
                requests.append(copy.deepcopy(kwargs));step=steps.pop(0)
                calls=None if isinstance(step,str) else [NS(id=f'check-{len(requests)}-{i}',type='function',function=NS(name=n,arguments=json.dumps(a))) for i,(n,a) in enumerate(step)]
                return NS(choices=[NS(finish_reason='stop' if calls is None else 'tool_calls',message=NS(content=step if calls is None else None,tool_calls=calls))])
            client=NS(chat=NS(completions=NS(create=completion)))
            with patch.object(agent, 'llm_config', return_value=('https://unused.invalid/v1','protocol-only','not-a-key')), patch.object(agent, 'OpenAI') as factory:
                factory.return_value.__enter__.return_value=client
                waiting=tasks.create_task({'question':'检查营养并等待补充'},path=path)
                assert waiting['status']=='waiting_input' and waiting['loaded_skills']==['combined','method_a']
                saved=tasks.load_task(waiting['id'],path)
                first_messages=copy.deepcopy(saved['messages']);first_logs=copy.deepcopy(saved['tool_calls'])
                initial=requests[0]['messages'][0]['content']
                assert '# 测试方法' not in initial and '# 新正文' not in initial
                (root/'method_a'/'SKILL.md').write_text('已删除原文并改动')
                write_skill(root,'later')
                final=tasks.reply_task(waiting['id'],{'answer':'每天1.8公斤'},path=path)
                assert final['id']==waiting['id'] and final['status']=='completed'
                resumed=tasks.load_task(final['id'],path)
                assert resumed['messages'][:len(first_messages)]==first_messages
                assert resumed['tool_calls'][:len(first_logs)]==first_logs
                assert resumed['context']['skill_snapshot']==saved['context']['skill_snapshot']
                assert 'later' not in names(resumed['context']['skill_snapshot'])
                bodies=[json.loads(m['content']) for m in resumed['messages'] if m['role']=='tool' and 'already_loaded' in m['content']]
                assert sum('content' in b for b in bodies)==2 and bodies[-1]['already_loaded']
                assert all(set(r['available_tools'])==allowed for r in final['round_tools'])
                assert all(t['status']=='success' for t in final['tool_calls'])
                assert all('content' not in t['result'] for t in final['tool_calls'] if t['name']=='load_skill')
            # Upgrade boundary: no writes, permission expansion or trace changes on old reply.
            old_context=copy.deepcopy(saved['context']);old_context.pop('skill_snapshot')
            old_context['runtime']['server_allowed_tools']=['find_objects','load_skill']
            with db.connect(path) as c:
                c.execute("UPDATE decision_tasks SET status='waiting_input',context_json=? WHERE id=?",(json.dumps(old_context),final['id']))
            before=tasks.load_task(final['id'],path)
            assert tasks.task_detail(final['id'],path)['compatibility_note']
            rejected(lambda:tasks.reply_task(final['id'],{'answer':'继续'},path=path),'旧版')
            assert tasks.load_task(final['id'],path)==before
            assert agent.saved_tool_permissions({'server_allowed_tools':['find_objects']})=={'find_objects'}
            print('PASS: authorized tools before loading, no privilege changes, unknown/forbidden tools rejected, real persistence/resume paths, metadata-only initial context, no duplicate bodies and old tasks unchanged (protocol stand-in, not real-model validation).')
    print('All Skill checks passed; temporary database and Skills removed.')


if __name__=='__main__':main()
