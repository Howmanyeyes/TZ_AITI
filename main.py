# app.py
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, conint
import asyncpg
import os

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/shop")
app = FastAPI(title="Order Items API")

class AddItemIn(BaseModel):
    product_id: int
    qty: conint(gt=0)

async def get_conn():
    return await asyncpg.connect(DATABASE_URL)

@app.post("/orders/{order_id}/items")
async def add_item(order_id: int, body: AddItemIn):
    async with await get_conn() as conn:
        async with conn.transaction():
            # 1) проверка заказа
            order = await conn.fetchrow("SELECT id, status FROM orders WHERE id=$1 FOR UPDATE", order_id)
            if not order:
                raise HTTPException(404, "Order not found")
            if order["status"] != "OPEN":
                raise HTTPException(409, "Order is not open")

            # 2) проверка товара и резерва склада (атомарно)
            upd = await conn.execute("""
                UPDATE products
                SET qty_in_stock = qty_in_stock - $2
                WHERE id = $1 AND qty_in_stock >= $2
            """, body.product_id, body.qty)
            if upd.split()[-1] == "0":  # affected rows = 0
                raise HTTPException(409, "Not enough stock or product not found")

            # 3) upsert позиции заказа (увеличиваем qty)
            # берём цену товара на момент добавления
            price_row = await conn.fetchrow("SELECT price FROM products WHERE id=$1", body.product_id)
            price = price_row["price"]

            await conn.execute("""
                INSERT INTO order_items(order_id, product_id, qty, price_at_order)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (order_id, product_id)
                DO UPDATE SET qty = order_items.qty + EXCLUDED.qty
            """, order_id, body.product_id, body.qty, price)

            return {"ok": True, "order_id": order_id, "product_id": body.product_id, "added_qty": body.qty}
