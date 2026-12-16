using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Xml.Linq;

namespace RevisionDesk {
public static class AliyunTranslation {
 const string Algorithm="ACS3-HMAC-SHA256";
 const string FormContent="application/x-www-form-urlencoded";
 static string Hex(byte[] value){return BitConverter.ToString(value).Replace("-","").ToLowerInvariant();}
 static string Hash(byte[] value){using(var sha=SHA256.Create())return Hex(sha.ComputeHash(value));}
 public static byte[] Body(string text,string from,string to,string scene="general"){
  var fields=new SortedDictionary<string,string>(StringComparer.Ordinal){
   {"FormatType","text"},{"Scene",scene},{"SourceLanguage",from=="zh-CN"?"zh":from},{"SourceText",text},{"TargetLanguage",to=="zh-CN"?"zh":to}
  };
  return Encoding.UTF8.GetBytes(String.Join("&",fields.Select(field=>field.Key+"="+WebUtility.UrlEncode(field.Value))));
 }
 public static SortedDictionary<string,string> Headers(string host,string access,string secret,byte[] body,DateTimeOffset now,string nonce,string action="TranslateGeneral"){
  var headers=new SortedDictionary<string,string>(StringComparer.Ordinal){
   {"content-type",FormContent},{"host",host},{"x-acs-action",action},
   {"x-acs-content-sha256",Hash(body)},{"x-acs-date",now.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'",CultureInfo.InvariantCulture)},
   {"x-acs-signature-nonce",nonce},{"x-acs-version","2018-10-12"}
  };
  string signed=String.Join(";",headers.Keys);
  string canonical="POST\n/\n\n"+String.Concat(headers.Select(item=>item.Key+":"+item.Value+"\n"))+"\n"+signed+"\n"+headers["x-acs-content-sha256"];
  string toSign=Algorithm+"\n"+Hash(Encoding.UTF8.GetBytes(canonical));
  using(var mac=new HMACSHA256(Encoding.UTF8.GetBytes(secret))){
   string signature=Hex(mac.ComputeHash(Encoding.UTF8.GetBytes(toSign)));
   headers["Authorization"]=Algorithm+" Credential="+access+",SignedHeaders="+signed+",Signature="+signature;
  }
  return headers;
 }
 public static Uri Endpoint(string value){
  if(String.IsNullOrWhiteSpace(value))value="https://mt.aliyuncs.com";
  Uri uri;
  if(!Uri.TryCreate(value,UriKind.Absolute,out uri)||uri.Scheme!="https"||!uri.IsDefaultPort||uri.AbsolutePath!="/"||
     uri.Query.Length!=0||uri.Fragment.Length!=0||uri.UserInfo.Length!=0||!uri.IdnHost.EndsWith(".aliyuncs.com",StringComparison.OrdinalIgnoreCase))
   throw new IOException("请填写阿里云机器翻译的 HTTPS 服务地址，例如 https://mt.aliyuncs.com。");
  return uri;
 }
 public static string Result(Dictionary<string,object> response){
  object code,data,translation;
  if(!response.TryGetValue("Code",out code)||Convert.ToString(code)!="200"){
   if(Convert.ToString(code)=="10002")throw new IOException("阿里云翻译服务暂时异常 (10002)");
   throw new IOException("阿里云翻译返回错误 "+Convert.ToString(code)+"，请核对服务配置和错误码。");
  }
  if(!response.TryGetValue("Data",out data)||!(data is Dictionary<string,object>)||
     !((Dictionary<string,object>)data).TryGetValue("Translated",out translation)||String.IsNullOrWhiteSpace(Convert.ToString(translation)))
   throw new IOException("阿里云未返回译文。");
  return Convert.ToString(translation);
 }
 public static readonly string[] Scenes={"title","description","communication","medical","social","finance"};
 public static string ProfessionalScene(string scene){
  if(!Scenes.Contains(scene))throw new IOException("请在翻译设置选择阿里云专业版领域。");
  return scene;
 }
 public static string Translate(XElement config,string text,string from,string to,string provider="aliyun"){
  bool professional=provider=="aliyunPro";
  string scene=professional?ProfessionalScene((string)config.Attribute("aliyunProScene")):"general";
  string access=(string)config.Attribute("aliyunId"),secret=DomesticTranslation.ReadSecret(config,"aliyun");
  if(String.IsNullOrWhiteSpace(access)||String.IsNullOrWhiteSpace(secret))throw new IOException("请在设置中填写阿里云 AccessKey ID 和 Secret。");
  var endpoint=Endpoint((string)config.Attribute("aliyunEndpoint"));
  var chunks=Files.EnglishChunks(text,4800).Where(chunk=>!String.IsNullOrWhiteSpace(chunk)).ToList();
  TranslationQuota.Check(config,provider,chunks.Sum(chunk=>TranslationQuota.Characters(chunk)));
  var result=new List<string>();
  foreach(string chunk in chunks){
   var now=DateTimeOffset.UtcNow;
   byte[] body=Body(chunk,from,to,scene);
   var headers=Headers(endpoint.IdnHost,access,secret,body,now,Guid.NewGuid().ToString("N"),professional?"Translate":"TranslateGeneral");
   var request=(HttpWebRequest)WebRequest.Create(endpoint);
   request.Method="POST";request.ContentType=FormContent;request.ContentLength=body.Length;
   request.Timeout=18000;request.ReadWriteTimeout=18000;request.AllowAutoRedirect=false;
   foreach(var header in headers.Where(item=>item.Key!="host"&&item.Key!="content-type"))request.Headers[header.Key]=header.Value;
   TranslationQuota.Send(config,provider,TranslationQuota.Characters(chunk),now);
   using(var output=request.GetRequestStream())output.Write(body,0,body.Length);
   using(var response=request.GetResponse())using(var reader=new StreamReader(response.GetResponseStream(),Encoding.UTF8))
    result.Add(Result(new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(reader.ReadToEnd())));
  }
  return String.Join("\n",result);
 }
}
}
