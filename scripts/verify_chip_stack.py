"""真实 Java/MySQL/MCP 联调：仅在芯片库内创建和清理 CL-TEST-* 测试记录。"""
import asyncio
import argparse
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlparse
from uuid import uuid4

import yaml

from procurement_agent_paths import resolve_procurement_agent_root

ROOT = Path(__file__).resolve().parents[1]
AGENT_ROOT = resolve_procurement_agent_root(ROOT)
sys.path.insert(0, str(AGENT_ROOT/'src'))
import httpx
import pymysql
from fastmcp import Client
from mcp_server.server_main import mcp
from agent import env_utils as env


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live-mcp', action='store_true', help='额外验证已启动的 ERP MCP HTTP 服务')
    parser.add_argument('--live-chat', action='store_true', help='额外验证已启动的 Procurement FastAPI SSE 服务')
    parser.add_argument('--agent-backend-url', help='覆盖 Procurement FastAPI 地址，默认 http://127.0.0.1:${BACKEND_PORT}')
    return parser.parse_args()


async def main(args):
    database = os.getenv('CHIP_VERIFY_DATABASE', 'chip_supply_db')
    if not database.startswith('chip_'):
        raise RuntimeError('联调仅允许 chip_ 前缀的教学数据库')
    db = pymysql.connect(
        host=os.getenv('CHIP_VERIFY_HOST', env.get_env('MYSQL_HOST', 'localhost')),
        port=int(os.getenv('CHIP_VERIFY_PORT', env.get_env('MYSQL_PORT', '3306'))),
        user=os.getenv('CHIP_DB_USER', env.get_env('MYSQL_USER', 'root')),
        password=os.getenv('CHIP_DB_PASSWORD', env.get_env('MYSQL_PASSWORD', '')),
        database=database,
        autocommit=True,
    )
    cursor=db.cursor()
    cursor.execute("SELECT version FROM chip_dataset")
    assert ('chip-lab-v2',) in cursor.fetchall()
    catalog=json.loads((ROOT/'docs/chip_catalog.json').read_text(encoding='utf-8'))
    mapping=yaml.safe_load((AGENT_ROOT/'src/skills/procurement/supplier-price-urls/data/url_mapping.yaml').read_text(encoding='utf-8'))
    generated_seed_header = '-- 自动生成：python3 scripts/generate_chip_assets.py；重复导入不覆盖已有业务记录。\n'
    seed_sql = (ROOT/'src/main/resources/db/seed.sql').read_text(encoding='utf-8')
    exported_sql = (ROOT/'docs/database_schema.sql').read_text(encoding='utf-8')
    agent_seed_sql = (AGENT_ROOT/'chip_supply_db.sql').read_text(encoding='utf-8')
    assert seed_sql.startswith(generated_seed_header)
    assert seed_sql in exported_sql
    expected_agent_seed = seed_sql.removeprefix(generated_seed_header).replace('\r\n', '\n').removesuffix('\n')
    actual_agent_seed = agent_seed_sql.replace('\r\n', '\n').removesuffix('\n')
    assert expected_agent_seed == actual_agent_seed
    marker='CL-TEST-'+uuid4().hex[:12]
    test_order_ids=[]
    test_part_id=None
    async with httpx.AsyncClient(base_url=env.JAVA_API_BASE_URL,timeout=20,trust_env=False) as api:
        async def request(method,path,expected=200,**kwargs):
            res=await api.request(method,path,**kwargs)
            res.raise_for_status()
            result=res.json()
            if expected==200: assert result['code']==200,(path,result)
            else: assert result['code']!=200,(path,result)
            return result.get('data')
        try:
            first=await request('GET','/parts/page?current=1&size=5')
            second=await request('GET','/parts/page?current=2&size=5')
            assert first['total']>=24 and len(first['records'])==5
            assert not {p['id'] for p in first['records']} & {p['id'] for p in second['records']}
            for sample in catalog['parts']:
                part=(await request('GET','/parts/search',params={'name':sample['partCode']}))[0]
                assert part['manufacturerPartNumber']==sample['manufacturerPartNumber']
                assert part['packageType']==sample['packageType']
                assert part['minOrderQuantity']==sample['minOrderQuantity']
                assert part['leadTimeDays']==sample['leadTimeDays']
            matching=await request('GET','/parts/search?name=EDU-MCU-32A')
            assert len(matching)==2
            parts_by_name = {part['name']: part for part in catalog['parts']}
            for entry in mapping['mappings']:
                quote_path = urlparse(entry['url']).path
                part = parts_by_name[entry['part_name']]
                res=await api.get('..'+quote_path)
                assert res.status_code==200 and part['manufacturerPartNumber'] in res.text and entry['supplier'] in res.text
            cursor.execute('SELECT COUNT(*) FROM purchase_order o WHERE ABS(o.total_amount-(SELECT COALESCE(SUM(d.subtotal),0) FROM order_detail d WHERE d.order_id=o.id AND d.deleted=0))>0.001')
            assert cursor.fetchone()[0]==0,'采购金额与明细不一致'
            for path in ['/statistics/dashboard','/statistics/monthly-trend','/inventory/warning','/orders/search-details?partName=EDU-MCU-32A']:
                assert await request('GET',path) is not None
            sample=matching[0]
            for quantity in [0, -1, sample['minOrderQuantity']-1]:
                await request('POST','/orders/create',expected=400,json={'orderNumber':marker,'orderDetail':[{'partId':sample['id'],'quantity':quantity,'unitPrice':sample['purchasePrice']}]})
            await request('POST','/orders/create',expected=400,json={'orderNumber':marker,'orderDetail':[]})
            created=await request('POST','/orders/create',json={'orderNumber':marker,'remark':'联调临时记录','totalAmount':0.01,'orderDetail':[{'partId':sample['id'],'quantity':sample['minOrderQuantity'],'unitPrice':sample['purchasePrice']}]})
            order_id=created['id'];test_order_ids.append(order_id)
            assert abs(created['totalAmount']-sample['minOrderQuantity']*sample['purchasePrice'])<.01
            original=await request('GET',f'/orders/get/{order_id}')
            cursor.execute('INSERT INTO logistics(order_id,logistics_company,tracking_number) VALUES(%s,%s,%s)',(order_id,'教学联调物流',marker))
            async with Client(mcp) as client:
                result=await client.call_tool('part_search',{'name':'EDU-MCU-32A'})
                assert not result.is_error and 'EDU-MCU-32A' in str(result.content)
                result=await client.call_tool('inventory_warning',{})
                assert not result.is_error
                result=await client.call_tool('order_update',{'order_id':order_id,'remark':'修改交期演示，保留主单和物流'})
                assert not result.is_error and 'error' not in str(result.data).lower(), result
                result=await client.call_tool('order_search_details',{'part_name':'EDU-MCU-32A'})
                assert not result.is_error and 'manufacturerPartNumber' in str(result.content)
            modified=await request('GET',f'/orders/get/{order_id}')
            assert modified['orderNumber']==marker and modified['orderTime']==original['orderTime']
            assert modified['totalAmount']==original['totalAmount']
            assert modified['orderDetail'][0]['id']==original['orderDetail'][0]['id']
            cursor.execute('SELECT COUNT(*) FROM logistics WHERE order_id=%s',(order_id,));assert cursor.fetchone()[0]==1
            await request('PATCH',f'/orders/update-status/{order_id}?status=8',expected=400)
            await request('PUT',f'/orders/update/{order_id}',json={'orderDetail':[{'partId':sample['id'],'quantity':sample['minOrderQuantity']*2,'unitPrice':sample['purchasePrice']}]})
            modified=await request('GET',f'/orders/get/{order_id}')
            assert modified['totalAmount']==original['totalAmount']*2
            cursor.execute('SELECT COUNT(*) FROM logistics WHERE order_id=%s',(order_id,));assert cursor.fetchone()[0]==1
            # 使用新建测试物料验证库存，不修改教学样本库存。
            part=await request('POST','/parts/create',json={'partCode':marker,'name':'联调临时芯片','category':'微控制器','manufacturerPartNumber':marker,'packageType':'QFP-48','minOrderQuantity':10,'leadTimeDays':7,'stockWarningValue':20,'purchasePrice':1.20,'unit':'片','supplierId':sample['supplierId']})
            test_part_id=part['id']
            await request('POST',f'/inventory/inbound?partId={test_part_id}&quantity=20&warehouseLocation=ESD-TEST')
            warnings=await request('GET','/inventory/warning')
            assert any(w['partId']==test_part_id for w in warnings),'安全库存等值边界未预警'
            await request('POST',f'/inventory/outbound?partId={test_part_id}&quantity=21',expected=400)
            await request('POST',f'/inventory/outbound?partId={test_part_id}&quantity=5')
            inventory=await request('GET','/inventory/page?partName=联调临时芯片')
            assert inventory['records'][0]['currentQuantity']==15
            assert inventory['records'][0]['partDetail']['manufacturerPartNumber']==marker
            if args.live_mcp:
                async with Client(env.ERP_MCP_URL) as live:
                    vendor=await live.call_tool('supplier_query',{'supplier_id':1})
                    assert not vendor.is_error and '晶穹' in str(vendor.content),vendor
                    result=await live.call_tool('part_search',{'name':'EDU-MCU-32A'})
                    assert not result.is_error and 'EDU-MCU-32A' in str(result.content) and 'QFP-48' in str(result.content)
                print('PASS: running MCP service points at chip inventory:', env.ERP_MCP_URL)
            if args.live_chat:
                thread='chip-chat-test-'+uuid4().hex
                agent_backend_url = args.agent_backend_url or env.get_env(
                    'AGENT_BACKEND_URL',
                    f"http://127.0.0.1:{env.get_env('BACKEND_PORT', '8090')}",
                )
                async with httpx.AsyncClient(base_url=agent_backend_url, timeout=180, trust_env=False) as chat:
                    events=[]
                    try:
                        async with asyncio.timeout(180):
                            async with chat.stream('POST','/api/chat/stream',json={'thread_id':thread,'message':'请查询 EDU-MCU-32A 的供应商、封装、MOQ 和交期，只返回表格，不生成图表或报告文件，不执行任何订单写操作。'}) as response:
                                response.raise_for_status()
                                async for line in response.aiter_lines():
                                    if line.startswith('data: '):
                                        event=json.loads(line[6:]);events.append(event)
                                        if event.get('type')=='error': raise AssertionError(event)
                        output=''.join(e.get('content','') for e in events if e.get('type')=='token')
                        assert any(e.get('type')=='done' for e in events), '聊天没有完成'
                        assert 'EDU-MCU-32A' in output and 'QFP-48' in output and '晶穹' in output and '硅原' in output, output
                        (ROOT/'docs/chip-chat-verification.txt').write_text('芯链智能体只读查询验证；不执行订单操作。\n\n'+output+'\n', encoding='utf-8')
                        print('PASS: live model → chip analyst → MCP → Java/MySQL → streamed chip supplier table.')
                    finally:
                        await chat.delete('/api/history/'+thread)

            print('PASS: 24 material contracts, 24 quotation pages, pagination, totals, MOQ validation, real MCP queries/partial update, logistics preservation and inventory boundaries.')
        finally:
            for order_id in test_order_ids:
                cursor.execute('DELETE FROM purchase_order WHERE id=%s',(order_id,))
            if test_part_id:
                cursor.execute('DELETE FROM part WHERE id=%s AND part_code=%s',(test_part_id,marker))
            db.close()

if __name__=='__main__':
    asyncio.run(main(parse_args()))
