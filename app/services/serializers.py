from app.services.orders import local_time

def serialize_order(order):
    time = local_time(order.created_at)
    audit = order.void_record if order.status == "Cancelled" else None
    return {"id": str(order.order_uuid), "display_number": order.display_number, "customer": order.customer_name, "phone": order.phone,
            "table_name": order.table_name, "note": order.note, "payment": order.payment, "payment_status": order.payment,
            "source": order.source, "status": order.status, "archived": order.archived,
            "void": {"reason": audit.reason, "admin_username": audit.admin_username,
                     "original_payment": audit.original_payment, "original_status": audit.original_status,
                     "original_amount": float(audit.original_amount), "voided_at": local_time(audit.voided_at)} if audit else None,
            "total": float(order.total), "time": time, "created": time,
            "lines": [{"id": l.menu_item_id, "name": l.item_name, "qty": l.quantity,
                       "price": float(l.unit_price), "subtotal": float(l.subtotal)} for l in order.lines]}

def serialize_menu(categories, items):
    return {"categories": [{"id": c.id, "name": c.name, "position": c.position,
                             "is_active": c.is_active} for c in categories],
            "items": [{"id": i.id, "name": i.name, "category_id": i.category_id,
                       "category": i.category.name, "price": float(i.price), "image": i.image,
                       "position": i.position, "visible": i.visible} for i in items]}

