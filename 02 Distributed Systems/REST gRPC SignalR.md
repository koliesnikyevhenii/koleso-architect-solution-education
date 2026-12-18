![[Pasted image 20260318082342.png]]
- **REST** is the “public storefront” — open to any client, perfect for broad integrations.
- **gRPC** is the “private high‑speed tunnel” — used behind the scenes where speed and efficiency matter most.
- **SignalR** is the “live wire” — keeping users instantly in sync with what’s happening.
-![[Pasted image 20260318083054.png]]
## REST Minimal API
`app.MapGet("/api/orders/{id}", (int id) =>  
OrderStore.TryGet(id, out var order)  
? Results.Ok(order)  
: Results.NotFound()  
);`

## gRPC
`public override Task<OrderReply> GetOrder(GetOrderRequest req,  
`ServerCallContext ctx)`  
`{`  
`var order = OrderStore.Get(req.Id)`  
`?? throw new RpcException(new Status(StatusCode.NotFound,`  
`"Order not found"));`  
  
`return Task.FromResult(new OrderReply`  
`{ Id = order.Id, Customer = order.Customer, Total = (double)order.Total`  
`});`  
`}`

![[Pasted image 20260318083724.png]]

## SignalR
![[Pasted image 20260318083807.png]]
![[Pasted image 20260318083818.png]]
![[Pasted image 20260318083830.png]]

> [!tip] Полный курс
> Подробно по gRPC и SignalR: [[gRPC и SignalR — курс/00 — Оглавление|gRPC и SignalR — курс]].
