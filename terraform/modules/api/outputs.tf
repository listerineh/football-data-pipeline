output "api_url" {
  description = "Invoke URL of the HTTP API"
  value       = aws_apigatewayv2_stage.default.invoke_url
}

output "api_id" {
  description = "ID of the HTTP API"
  value       = aws_apigatewayv2_api.http.id
}
